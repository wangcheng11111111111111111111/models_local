import sys
import time
from pathlib import Path

# 直接运行此文件时，优先从 backend 加载 config 包，避免同目录的 config.py 遮蔽它。
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import GGML_TYPE_Q8_0, Llama
from memory_knowledge_store import memory_store
from memory_knowledge_store.auto_memory import Learner
from config import config as app_config
from memory_knowledge_store.chat_context import prepare_context, InferenceGate, cancel_chat_refinements


def load_model(model_path=None, context_size=None):
    model_path = model_path or app_config.MODEL_PATH
    context_size = context_size or app_config.CONTEXT_SIZE
    print(f"正在加载模型：{model_path}...")
    start = time.perf_counter()

    llm = Llama(
        model_path=str(model_path),

        # GPU 加速
        n_gpu_layers=-1,
        offload_kqv=True,
        flash_attn=True,

        # 上下文与批处理
        n_ctx=context_size,
        type_k=GGML_TYPE_Q8_0,
        type_v=GGML_TYPE_Q8_0,
        n_batch=512,
        n_ubatch=128,

        # CPU 线程
        n_threads=8,
        n_threads_batch=8,

        # 内存优化
        use_mmap=True,
        use_mlock=False,

        # 关闭调试日志
        verbose=False
    )

    print(f"模型加载成功，耗时 {time.perf_counter() - start:.2f} 秒")
    return llm


def generate(llm, messages, temperature=0.7, max_tokens=2048):
    response = llm.create_chat_completion(
        messages=messages, max_tokens=max_tokens, temperature=temperature,
        top_p=0.9, top_k=40, repeat_penalty=1.05, stream=True
    )
    for chunk in response:
        content = chunk["choices"][0]["delta"].get("content")
        if content:
            yield content


def chat():
    llm = load_model()
    gate = InferenceGate()
    learner = Learner(gate, lambda: llm)
    memory = {}
    messages = [
        {
            "role": "system",
            "content": ""
        }
    ]

    print("输入 /clear 清空对话")
    print("输入 /exit 退出程序")

    while True:
        user_input = input("\n用户：").strip()

        if not user_input:
            continue

        if user_input == "/exit":
            cancel_chat_refinements("cli")
            learner.close(drain=True)
            break

        if user_input == "/clear":
            cancel_chat_refinements("cli")
            memory.clear()
            messages = [
                {
                    "role": "system",
                    "content": ""
                }
            ]
            print("对话历史已清空")
            continue

        messages[0]["content"] = memory_store.store.system_prompt()[0]
        messages.append({
            "role": "user",
            "content": user_input
        })

        print("\nAI：", end="", flush=True)

        start = time.perf_counter()
        first_token_time = None
        answer = ""

        gate.acquire_foreground()
        try:
            prompt, limit, updated, used = prepare_context(
                llm, messages, 2048, memory,
                lambda: print("正在压缩早期对话…", flush=True), gate, "cli", cli=True
            )
            memory = updated
            for content in generate(llm, prompt, max_tokens=limit):
                if content:
                    if first_token_time is None:
                        first_token_time = time.perf_counter()

                    print(content, end="", flush=True)
                    answer += content

            learner.submit(user_input)
            elapsed = time.perf_counter() - start

            messages.append({
                "role": "assistant",
                "content": answer
            })

            token_count = len(
                llm.tokenize(
                    answer.encode("utf-8"),
                    add_bos=False
                )
            )

            print(f"\n\n生成耗时：{elapsed:.2f} 秒")
            print(f"输出 Token 数（估算）：{token_count}")
            print(f"输入上下文：{used}/{llm.n_ctx()}，已归档 {memory.get('count', 0)} 条消息")
            print(f"平均速度：{token_count / max(elapsed, 0.001):.2f} tokens/s")

            if first_token_time is not None:
                print(f"首字延迟：{first_token_time - start:.2f} 秒")

        except Exception as e:
            messages.pop()
            print(f"\n推理失败：{e}")
        finally:
            gate.release_foreground()


if __name__ == "__main__":
    chat()
