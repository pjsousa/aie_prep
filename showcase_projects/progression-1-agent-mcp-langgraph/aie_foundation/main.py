from ollama import Client

client = Client(host="http://localhost:11434")

response = client.chat(
    model="qwen2.5-coder:1.5b",
    messages=[{"role": "user", "content": "Give me a one-line hello from my home Ollama server."}],
)

print(response.message.content)
