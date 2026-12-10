from pydantic_ai.providers.openai_chatgpt import OpenAIChatGPTCredentials


def make_credentials(plan_usage: bool = True) -> OpenAIChatGPTCredentials:
    scope = "openid offline_access" + (" chatgpt.tokens.use.direct" if plan_usage else "")
    return OpenAIChatGPTCredentials(
        client_id="client-123", access_token="a", refresh_token="r", id_token="i", scope=scope
    )
