# Contributing to NYX

Start with the [demo](README.md#quick-start). Use synthetic conversations and a disposable NYX_HOME for experiments. Keep personal profiles, backups, credentials, model weights and local calibration files out of commits.

Branch from main. Describe the behavior you changed, how to reproduce it and which checks you ran. For a scheduling change, include evidence of when work starts and stops. For a HUD change, include a screenshot from a clean demo profile.

~~~sh
uv sync --locked --group dev
uv run ruff check src tests eval
uv run mypy src
uv run pytest tests -m "not live"
~~~

Label simulated and live results separately. For live measurements include the model tags, hardware, context size and configuration. See the [evaluation rubrics](eval/rubrics/README.md).
