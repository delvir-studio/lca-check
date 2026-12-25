# PROBE: Nebius Token Factory (read 2026-12-21, public docs only, no account or key)

Each URL fetched once. Pages that returned 403 are listed at the bottom.

| Question | Answer | Source | Status |
|---|---|---|---|
| Nemotron 3.5 Super VL served? | Yes, named as a Serverless replacement model: `nvidia/Nemotron-3.5-Super-VL` ("the only VL model"). Replaces `nvidia/nemotron-3-super-120b-a12b`, `nvidia/Nemotron-3-Ultra-550b-a55b`, `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B`, which leave Serverless on 2026-12-21. Also named: `nvidia/Nemotron-3_5-Lightning`. | https://docs.tokenfactory.nebius.com/model-deprecations-december-2026.md | Verified from a notice; exact id spelling should be confirmed with GET /models once a key exists |
| OpenAI-compatible? Base URL | Yes. `https://api.tokenfactory.nebius.com/v1/`, endpoint `/chat/completions`, Bearer key from env var `NEBIUS_API_KEY`; official OpenAI SDKs work by swapping base URL and key. Regional URLs exist: `https://api.tokenfactory.<region>.nebius.com/v1/`. | https://docs.tokenfactory.nebius.com/ and https://docs.tokenfactory.nebius.com/public-serverless.md | Verified |
| Image input? | Yes, in the chat messages: an image URL or a base64-encoded image in the request. The doc example uses a different model (`Qwen/Qwen2-VL-72B-Instruct`). No size or format limits stated. | https://docs.tokenfactory.nebius.com/api-reference/examples/vision-capabilities.md | Input method verified; size limits NOT published on that page |
| Price per 1M tokens | Not found in public docs. Pricing lives on https://tokenfactory.nebius.com/organization/prices (403 to our fetcher). Billing doc has no figures. | https://docs.tokenfactory.nebius.com/other-capabilities/billing-new.md | UNVERIFIED |
| Rate limits | Docs give no per-model defaults ("find the defaults in the Rate Limits section of Token Factory", needs an account). Illustrative baseline only: 60 RPM / 400,000 TPM. Auto-scale: +20% next 15-min window when usage >= 80%; -1/3 when <= 50%; ceiling 4x base, beyond that Enterprise. Startup and Enterprise tiers exist. | https://docs.tokenfactory.nebius.com/ai-models-inference/rate-limits.md | Partly verified; actual defaults UNVERIFIED |
| PDF input? | Not documented anywhere we read. Plan to rasterize PDF pages to images (PNG/JPEG) first. | vision page above, plus https://docs.tokenfactory.nebius.com/ (no PDF mention) | UNVERIFIED; assume rasterize |

## Notes
- The old docs.nebius.com/studio/... URLs 308-redirect to docs.tokenfactory.nebius.com.
- dev.nebius.com (https://dev.nebius.com/) mentions only "Serve open-source models via an OpenAI-compatible API"; no model ids, prices or limits.
- Full doc index: https://docs.tokenfactory.nebius.com/llms.txt (no page there mentions Nemotron except the December 2026 deprecation notice).
- Not read: https://docs.tokenfactory.nebius.com/api-reference/models/list-models.md (the live `/models` call needs a key).
- Blocked (HTTP 403): https://tokenfactory.nebius.com/ and https://tokenfactory.nebius.com/organization/prices.

## Still to answer after the owner has a Builder Program key (capped, tiny tests)
1. GET /v1/models: exact Nemotron VL id and context length.
2. Prices (prices page, signed in).
3. One scanned-LCA page: accuracy, per-page token cost, max image size, and whether a PDF data URL is accepted.
4. Actual default rate limits.

## 2026-12-25: answers with a key

The table and notes above are the public-docs reading of 2026-12-21. Where they differ, this section is newer.

- **Model id:** `nvidia/Nemotron-3.5-Super-VL`, confirmed by `GET /v1/models`.
- **Reasoning:** on by default. It comes back in a separate `reasoning_content` field, which we never use or log. `max_tokens` 2000 failed every read with `finish_reason: length`; 8000 works.
- **Output format:** the strict `json_schema` `response_format` is honored.
- **Input:** base64 page images, about 2,082 image tokens per page at our size. PDF input was not tried.
- **Price (console):** $0.30 per 1M input tokens and $0.90 per 1M output tokens. The model page calls these "approximate".
- **Rate limit (account):** 2,000,000 tokens and 1,000 requests per minute.
- **Data retention:** zero data retention is ON at organization level.
- **Region:** the console showed us-north1. It is a shared endpoint and its location is dynamic, so do not promise a region.
- **Still open:** context length, maximum image size, PDF input, and any real certified filing.
