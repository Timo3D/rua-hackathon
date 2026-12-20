# Table-cleaning assistant app

This directory is for the [Tier 1 demo](../docs/ideas.md#tier-1-demo). The planned app compares a reference photo with the current table, identifies the marked spot to clear and shows the driver which item it chose. If the target is ambiguous, leave the table as it is.

Use the [taught poses](../poses/) for the selected spot and tray when the driver initiates the RUA job. Check that the other item is still in place and record the result in the [run log](../logs/runs.csv).

## Development setup

Start from `examples/python/agent_quickstart.py` in the RUA repo. Adapt its prompt, tools and camera selection for table cleanup. Create the project with Python 3.14.

```sh
uv init --python 3.14 && uv add 'hebbian-rua[openai]>=0.3.0'
```

See [Supervised table restoration](hardware.md) for the live camera setup, OpenAI preview and driver controls.

See [camera calibration](calibration.md) for the read-only measurement workflow.
