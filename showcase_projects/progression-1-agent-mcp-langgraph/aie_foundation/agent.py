from ollama import Client

client = Client(host="http://localhost:11434")

MODEL_GEMMA4 = "qwen2.5-coder:1.5b"


def run_agent(system_prompt: str, prompt: str) -> str | None:
    response = client.chat(
        model=MODEL_GEMMA4,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    )

    return response.message.content
