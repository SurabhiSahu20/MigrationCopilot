"""Translate the shared tool protocol into Gemini GenerateContent requests."""

import json
from types import SimpleNamespace

import httpx


class GeminiRequestError(RuntimeError):
    def __init__(self, status_code):
        self.status_code = status_code
        super().__init__(f"gemini_http_{status_code}")


def wire_body(request):
    tool_parts = {}
    contents = []
    for message in request["messages"]:
        role = "model" if message["role"] == "assistant" else "user"
        value = message["content"]
        if isinstance(value, str):
            parts = [{"text": value}]
        else:
            parts = []
            for block in value:
                if "_gemini_part" in block:
                    parts.append(block["_gemini_part"])
                    if block["type"] == "tool_use":
                        tool_parts[block["id"]] = block["_gemini_part"]["functionCall"]
                elif block["type"] == "tool_result":
                    call = tool_parts[block["tool_use_id"]]
                    response = {"name": call["name"], "response": {"result": json.loads(block["content"])}}
                    if "id" in call:
                        response["id"] = call["id"]
                    parts.append({"functionResponse": response})
        if parts:
            contents.append({"role": role, "parts": parts})
    body = {
        "systemInstruction": {"parts": [{"text": request["system"]}]},
        "contents": contents,
        "tools": [{"functionDeclarations": [
            {"name": tool["name"], "description": tool["description"], "parametersJsonSchema": tool["input_schema"]}
            for tool in request["tools"]
        ]}],
        "generationConfig": {"maxOutputTokens": request["max_tokens"], "thinkingConfig": {"thinkingLevel": "minimal"}},
        "toolConfig": {"functionCallingConfig": {"mode": "ANY"}},
    }
    if choice := request.get("tool_choice"):
        body["toolConfig"]["functionCallingConfig"]["allowedFunctionNames"] = [choice["name"]]
    return body


async def generate(model, body, api_key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        result = await client.post(url, headers={"x-goog-api-key": api_key}, json=body)
        if result.is_error:
            raise GeminiRequestError(result.status_code)
        data = result.json()
    candidate = next(iter(data.get("candidates", [])), {})
    blocks = []
    for index, part in enumerate(candidate.get("content", {}).get("parts", [])):
        if "functionCall" in part:
            call = part["functionCall"]
            blocks.append({"type": "tool_use", "id": call.get("id") or f"gemini-{len(body['contents'])}-{index}",
                           "name": call["name"], "input": call.get("args") or {}, "_gemini_part": part})
        elif "text" in part:
            blocks.append({"type": "text", "text": part["text"], "_gemini_part": part})
    metadata = data.get("usageMetadata", {})
    output = metadata.get("candidatesTokenCount", 0) + metadata.get("thoughtsTokenCount", 0)
    usage = {"input_tokens": metadata.get("promptTokenCount"), "output_tokens": output if metadata else None}
    return [SimpleNamespace(**block) for block in blocks], blocks, usage, candidate.get("finishReason")
