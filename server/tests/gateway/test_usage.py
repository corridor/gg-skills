import json

from ggskills.gateway.usage import AnthropicMeter, OpenAIMeter


def sse(*events: tuple[str, dict]) -> bytes:
    return b"".join(f"event: {n}\ndata: {json.dumps(d)}\n\n".encode() for n, d in events)


def test_anthropic_meter_sse():
    body = sse(
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "usage": {
                        "input_tokens": 10,
                        "cache_creation_input_tokens": 5,
                        "cache_read_input_tokens": 10,
                        "output_tokens": 1,
                    }
                },
            },
        ),
        ("content_block_start", {"type": "content_block_start", "index": 0}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "usage": {"output_tokens": 42}}),
        ("message_stop", {"type": "message_stop"}),
    )
    meter = AnthropicMeter()
    for i in range(0, len(body), 7):  # arbitrary chunk boundaries
        meter.feed(body[i : i + 7])
    assert (meter.input_tokens, meter.output_tokens, meter.cache_read_tokens) == (15, 42, 10)


def test_anthropic_feed_json():
    meter = AnthropicMeter()
    meter.feed_json(
        json.dumps({"usage": {"input_tokens": 3, "cache_read_input_tokens": 2, "output_tokens": 9}}).encode()
    )
    assert (meter.input_tokens, meter.output_tokens, meter.cache_read_tokens) == (3, 9, 2)


def test_openai_meter_sse():
    body = sse(
        ("response.output_text.delta", {"type": "response.output_text.delta", "delta": "hi"}),
        (
            "response.completed",
            {"type": "response.completed", "response": {"usage": {"input_tokens": 30, "output_tokens": 7}}},
        ),
    )
    meter = OpenAIMeter()
    meter.feed(body)
    assert (meter.input_tokens, meter.output_tokens) == (30, 7)


def test_openai_feed_json():
    meter = OpenAIMeter()
    meter.feed_json(json.dumps({"usage": {"input_tokens": 4, "output_tokens": 2}}).encode())
    assert (meter.input_tokens, meter.output_tokens) == (4, 2)


def test_openai_meter_splits_cached_tokens():
    meter = OpenAIMeter()
    meter.feed_json(
        json.dumps(
            {"usage": {"input_tokens": 30, "output_tokens": 7, "input_tokens_details": {"cached_tokens": 12}}}
        ).encode()
    )
    assert (meter.input_tokens, meter.output_tokens, meter.cache_read_tokens) == (18, 7, 12)
