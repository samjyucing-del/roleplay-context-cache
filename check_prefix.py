"""不调接口、不花钱，检查拼出来的请求是不是「前缀稳定」。

缓存是按前缀匹配的：上一次请求里断点之前的内容，要在这一次请求里原封不动地排在最前面。
这个脚本把连续两次请求摊平了逐块比对，告诉你能读到多少、要新写多少。
末尾拿三种常见的写法做对照，看它们在哪一块断掉。

    python3 check_prefix.py
"""

import copy
import json

from layout import accept_reply, build_request, state_block
from sample import BASE_STATE, LORE, RULES, SCRIPT


def flatten(req):
    """按接口渲染的顺序摊成一串块：system 在前，messages 在后。"""
    blocks = [("system", "system", b["text"], "cache_control" in b) for b in req["system"]]
    for m in req["messages"]:
        for b in m["content"]:
            blocks.append(("messages", m["role"], b["text"], "cache_control" in b))
    return blocks


def cached_prefix(req):
    """这次请求写进缓存的部分：到最后一个断点为止。"""
    blocks = flatten(req)
    last = max(i for i, b in enumerate(blocks) if b[3])
    return [b[:3] for b in blocks[: last + 1]]


def fixed_part(req):
    """断点以外、同样参与前缀的参数。"""
    return json.dumps({k: req[k] for k in ("model", "thinking", "output_config")}, sort_keys=True, ensure_ascii=False)


def compare(prev, cur):
    """上一次写下的前缀，这一次能读到多少个字。"""
    if fixed_part(prev) != fixed_part(cur):
        return 0, "型号或 thinking、effort 变了"
    old, new = cached_prefix(prev), [b[:3] for b in flatten(cur)]
    hit = 0
    for i, block in enumerate(old):
        if i >= len(new) or new[i] != block:
            where = "system" if block[0] == "system" else f"历史第 {i - 1} 块（{block[1]}）"
            return hit, f"在 {where} 断开"
        hit += len(block[2])
    return hit, "整段命中"


def size(req):
    return sum(len(b[2]) for b in flatten(req))


def new_story():
    return {"model": "claude-opus-5-5", "max_tokens": 1024, "effort": "low",
            "rules": RULES, "lore": LORE, "base_state": dict(BASE_STATE), "turns": []}


def fake_reply(n):
    return f"（第 {n} 轮的正文，一百来字。）" + "雾从海上漫过来。" * 12 + f"\n<aside>第 {n} 轮只给读者看的话。</aside>"


def report(label, prev, cur):
    total = size(cur)
    if prev is None:
        print(f"{label:<22} 一共 {total:>5} 字   第一次，全部新写")
        return
    hit, why = compare(prev, cur)
    print(f"{label:<22} 一共 {total:>5} 字   读到 {hit:>5} 字（{hit * 100 // total:>2}%）  {why}")
    return hit


def main():
    print("【这套排法】")
    story, prev = new_story(), None
    for n, (said, after) in enumerate(SCRIPT, 1):
        req = build_request(story, said)
        report(f"第 {n} 轮", prev, req)
        assert prev is None or compare(prev, req)[1] == "整段命中"
        accept_reply(story, said, fake_reply(n), after)
        prev = req

    # 重来：历史退一轮，她那句话原样再发。上一次请求的前缀它全都有。
    again = build_request(story, reroll=True)
    report("重来第 4 轮", prev, again)
    assert compare(prev, again)[1] == "整段命中"
    accept_reply(story, None, fake_reply("4b"), SCRIPT[-1][1], reroll=True)

    nxt = build_request(story, "我朝钟声的方向走过去。")
    report("第 5 轮（接新候选）", again, nxt)
    assert compare(again, nxt)[1] == "整段命中"

    # 切回旧候选再往下写：最后一条回复换了，但它之前的都还在。
    story["turns"][-1]["active"] = 0
    back = build_request(story, "我朝钟声的方向走过去。")
    report("第 5 轮（切回旧候选）", again, back)
    assert compare(again, back)[1] == "整段命中"

    print("\n【对照：三种会断掉的写法】")

    # 一、把状态写进 system。状态每轮都变，所以每轮从 system 开始全部重写。
    story, prev = new_story(), None
    for n, (said, after) in enumerate(SCRIPT, 1):
        req = build_request(story, said)
        state = story["turns"][-1]["cands"][0]["after"] if story["turns"] else story["base_state"]
        req["system"][0]["text"] = state_block(state) + "\n\n" + req["system"][0]["text"]
        if n >= 3:
            report(f"状态写进 system · 第 {n} 轮", prev, req)
        accept_reply(story, said, fake_reply(n), after)
        prev = req

    # 二、滑动窗口：只留最近两轮。最早的一轮被裁掉，后面每一块都往前挪了位置。
    story, prev = new_story(), None
    for n, (said, after) in enumerate(SCRIPT, 1):
        trimmed = copy.deepcopy(story)
        trimmed["turns"] = trimmed["turns"][-2:]
        req = build_request(trimmed, said)
        if n >= 3:
            report(f"只留最近两轮 · 第 {n} 轮", prev, req)
        accept_reply(story, said, fake_reply(n), after)
        prev = req

    # 三、在历史中间按固定深度插一条提醒（倒数第二条之前）。它每轮换位置，插入点之后全部重写。
    story, prev = new_story(), None
    for n, (said, after) in enumerate(SCRIPT, 1):
        req = build_request(story, said)
        if len(req["messages"]) >= 3:
            req["messages"][-3]["content"].append({"type": "text", "text": "（提醒：保持人物口吻。）"})
        if n >= 3:
            report(f"按深度插提醒 · 第 {n} 轮", prev, req)
        accept_reply(story, said, fake_reply(n), after)
        prev = req

    print("\n检查通过：这套排法每一轮都整段命中上一轮写下的前缀。")


if __name__ == "__main__":
    main()
