"""真的调接口，把每一轮的缓存数字打出来。会花一点钱（几轮短对话）。

    pip install anthropic
    export ANTHROPIC_API_KEY=你的钥匙
    python3 run_live.py

看三个数：
    cache_read_input_tokens       从缓存里读的，最便宜
    cache_creation_input_tokens   这一轮新写进缓存的，比原价贵一点
    input_tokens                  没进缓存的，原价

排对了的样子：第一轮全是「写」；从第二轮起，「读」是上一轮为止的全部内容，
「写」只有上一轮新增的一问一答，「原价」只剩这一轮的话和状态块。
"""

import anthropic

from layout import accept_reply, build_request
from sample import BASE_STATE, LORE, RULES, SCRIPT

client = anthropic.Anthropic()

story = {
    "model": "claude-opus-5-5", "max_tokens": 2000, "effort": "low",
    "rules": RULES, "lore": LORE, "base_state": dict(BASE_STATE), "turns": [],
}


def ask(req):
    resp = client.messages.create(**req)
    if resp.stop_reason == "refusal":
        raise SystemExit("这一轮被接口挡下了，换一句话再试。")
    text = "".join(b.text for b in resp.content if b.type == "text")
    return text, resp.usage


def show(label, usage):
    print(f"{label:<12} 读缓存 {usage.cache_read_input_tokens or 0:>6}   "
          f"写缓存 {usage.cache_creation_input_tokens or 0:>6}   "
          f"原价输入 {usage.input_tokens:>5}   输出 {usage.output_tokens:>5}")


for n, (said, after) in enumerate(SCRIPT, 1):
    text, usage = ask(build_request(story, said))
    accept_reply(story, said, text, after)
    show(f"第 {n} 轮", usage)

# 重来最后一轮：前缀和刚才那次请求一模一样，应该几乎全是「读」，一个字都不用新写。
text, usage = ask(build_request(story, reroll=True))
accept_reply(story, None, text, SCRIPT[-1][1], reroll=True)
show("重来第 4 轮", usage)

text, usage = ask(build_request(story, "我朝钟声的方向走过去。"))
show("第 5 轮", usage)
