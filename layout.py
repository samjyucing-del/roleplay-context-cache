"""把一轮请求拼出来。整个缓存策略都在这一个文件里。

顺序是这样的，从上到下越来越容易变：

    system[0]   写作规则            几乎不变
    system[1]   设定底本            几乎不变          ← 断点一
    messages    历史，只追加        每轮多两条
                最后一条 assistant                   ← 断点二
                这一轮的 user：她的话 + 状态块        每轮都变，不缓存

只用标准库。真正发请求在 run_live.py。
"""

import re

# 一小时还是五分钟，见 README「缓存留多久」。两个断点用同一个时长。
TTL = "1h"


def cache_control(ttl=TTL):
    return {"type": "ephemeral"} if ttl == "5m" else {"type": "ephemeral", "ttl": ttl}


def make_replay(raw):
    """回复落定的那一刻，把它变成「回传版」并存起来，以后每一轮都原样回传这一份。

    这里去掉的是只给用户看、不该进上下文的部分（例子里是 <aside>…</aside>）。
    要点不在去掉什么，在于只算一次：回传版一旦存下就不再改。
    每次临时从原文重新加工，哪天加工规则改了一个字，前面所有轮次的缓存就全废了。
    """
    text = re.sub(r"<aside\b[^>]*>.*?</aside\s*>", "", raw, flags=re.S | re.I)
    return text.rstrip()


def state_block(state):
    """会变的东西全在这里：时间、地点、变量、这一轮的临时要求。

    它只跟在最新一条 user 后面。不写进 system，不插进历史中间，也不留在历史里。
    """
    lines = ["<now>", "这一块是程序记的账，每一轮都是最新的，以它为准。"]
    for key, value in state.items():
        lines.append(f"{key}：{value}")
    lines.append("</now>")
    return "\n".join(lines)


def active(turn):
    return turn["cands"][turn["active"]]


def history_messages(turns):
    """历史只有两样：她的原话，和每一轮选中的那条回复的回传版。

    旧的状态块不在里面，thinking 也不在里面。
    """
    out = []
    for turn in turns:
        out.append({"role": "user", "content": [{"type": "text", "text": turn["user"]}]})
        out.append({"role": "assistant", "content": [{"type": "text", "text": active(turn)["replay"]}]})
    return out


def build_request(story, user_text=None, *, reroll=False, ttl=TTL):
    """story 的样子：
        {
          "model": "...", "max_tokens": 1024, "effort": "low",
          "rules": "写作规则", "lore": "设定底本",
          "base_state": {...},                      # 故事开始前的状态
          "turns": [{"user": "她的话",
                     "cands": [{"replay": "回传版", "after": {...}}],   # 重来一次多一条候选
                     "active": 0}],
        }
    reroll=True：重写最后一轮。历史退到上一轮，她那句话原样再发一次。
    """
    turns = story["turns"][:-1] if reroll else story["turns"]
    if reroll:
        user_text = story["turns"][-1]["user"]
    state = active(turns[-1])["after"] if turns else story["base_state"]

    messages = history_messages(turns)
    if messages:
        # 断点二：最后一条已经落定的回复。下一轮它还在原位，一字不差。
        messages[-1]["content"][-1]["cache_control"] = cache_control(ttl)
    messages.append({
        "role": "user",
        "content": [
            {"type": "text", "text": user_text},
            {"type": "text", "text": state_block(state)},     # 断点之后，随便变
        ],
    })
    return {
        # 型号、thinking、effort 一条线上钉死。换任何一个，缓存从头重写。
        "model": story["model"],
        "max_tokens": story["max_tokens"],
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": story["effort"]},
        "system": [
            {"type": "text", "text": story["rules"]},
            {"type": "text", "text": story["lore"], "cache_control": cache_control(ttl)},   # 断点一
        ],
        "messages": messages,
    }


def accept_reply(story, user_text, raw, after_state, *, reroll=False):
    """一条回复写完，记进故事。重来的那条挂在同一轮下面当另一条候选。"""
    cand = {"raw": raw, "replay": make_replay(raw), "after": after_state}
    if reroll:
        turn = story["turns"][-1]
        turn["cands"].append(cand)
        turn["active"] = len(turn["cands"]) - 1
    else:
        story["turns"].append({"user": user_text, "cands": [cand], "active": 0})
    return cand
