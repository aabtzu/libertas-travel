from fiat_lux_agents import LLMBase, SummaryBot, WebSearchBot

# Model constants, use these everywhere, never hardcode model strings
SONNET = "claude-sonnet-4-6"  # quality tasks: parsing, chat, reasoning
HAIKU = "claude-haiku-4-5-20251001"  # speed/cost tasks: classification, filtering


def make_llm(model=SONNET, max_tokens=2048) -> LLMBase:
    return LLMBase(model=model, max_tokens=max_tokens)


def make_summary_bot(description: str) -> SummaryBot:
    return SummaryBot(dataset_description=description, model=SONNET)


WEB_SEARCH_TIMEOUT_SECONDS = 60


def make_web_search_bot(model=SONNET) -> WebSearchBot:
    bot = WebSearchBot(model=model)
    # The default client has no usable timeout, so a stalled search would hang the request.
    bot.client = bot.client.with_options(timeout=WEB_SEARCH_TIMEOUT_SECONDS, max_retries=1)
    return bot
