# telemetry-diff

See what changed in your app's telemetry after an upgrade.

Upgrading a library or its OpenTelemetry instrumentation can rename or drop spans,
metrics and attributes. Your code still works and your tests still pass, but
dashboards and alerts go blank. `telemetry-diff` records your app's telemetry before
and after the upgrade and shows the difference.

> [!NOTE]
> This is an early version. Commands and output may change.

## Example

One OpenAI chat call, before and after upgrading
`opentelemetry-instrumentation-genai-openai` from 1.0b0 to 1.4b0:

```markdown
## May break dashboards (3)

- span `chat gpt-4o-mini`: attribute `openai.response.service_tier` removed
- metric `gen_ai.client.operation.duration` removed
- metric `gen_ai.client.token.usage` removed

## Added (8)

- span `chat gpt-4o-mini`: attribute `gen_ai.response.service_tier` added
- metric `gen_ai.client.inference.duration` added
- ...
```

## Install

You need Python 3.10 or newer and
[Weaver](https://github.com/open-telemetry/weaver/releases) on your `PATH`.
Tested with Weaver 0.30.0.

```sh
pip install git+https://github.com/oops-shlok/telemetry-diff
```

## Use

Your app must already export telemetry over OTLP. Any language should work, but only
Python has been tested so far.

1. Record a command that exercises your app, such as its tests:

   ```sh
   telemetry-diff record --output before -- pytest
   ```

2. Upgrade, then record the same command again:

   ```sh
   telemetry-diff record --output after -- pytest
   ```

3. Compare the two:

   ```sh
   telemetry-diff compare before after
   ```

`record` sets `OTEL_EXPORTER_OTLP_ENDPOINT` for your command, so telemetry goes to the
recording and not to your usual backend. Use `--protocol grpc` if your app exports
over gRPC.

`compare` only informs by default. Add `--fail-on-breaking` to exit with code 1 when
something may break, for example in CI.

## What it finds

- Spans, metrics and events that were added or removed
- Attributes added to or removed from a span, metric or event
- Resource attributes that were added or removed
- Changes to a metric's unit or instrument, a span's kind or an attribute's type

## Limits

- It only sees what your command does. Code that doesn't run isn't recorded.
- A rename is shown as one removal and one addition.
- Spans that share a name are combined.
- Log records without an event name aren't recorded.
- An app that sets its OTLP endpoint in code can't be redirected.

## How it relates to Weaver

[Weaver](https://github.com/open-telemetry/weaver) is OpenTelemetry's tool for working
with telemetry schemas. `telemetry-diff` uses `weaver registry infer` to make the
recordings. It does its own comparison because `weaver registry diff` reports added
and removed names, but not changes inside a span or metric, such as a new unit or a
missing attribute.

To check telemetry against the semantic conventions, use `weaver registry live-check`.

## Develop

```sh
uv run pytest
uv run ruff check .
```

## License

[Apache 2.0](LICENSE)
