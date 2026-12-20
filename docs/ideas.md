<a name="c-table-cleaning-assistant-current-direction"></a>

# Table-cleaning assistant

A tidy table looks different for everyone. A reference photo shows the robot which items you want to keep within reach.

## Tier 1 demo

**Set the scene.** Mark two pickup spots and a tray within reach of the SO-101. Put one lightweight item on the table and take the reference photo. Add a second item to the empty spot.

**Choose what to clear.** Show the reference photo and current view side by side. The OpenAI model identifies which spot holds the extra item. If the views match or the choice is unclear, leave the table alone.

**Clear the extra item.** The human driver starts the RUA job for the selected spot. Use [poses taught by hand](../poses/) for the pickup and tray. A bumped camera can change the apparent position of an object, so use the image only to choose between the marked spots.

**Score the run.** Check the tray and table after the move. Count a success only when the extra item is in the tray and the item in the reference photo stays in place. Record every attempt in [the run log](../logs/runs.csv).

## Feature tiers

| Tier | Capability | Example |
|---|---|---|
| **1 — MVP** | Clean up from a reference photo | Clear the extra item and restore the photographed setup. |
| 2 | Select an item through the camera | Point to the item you want cleared while you work. |
| 3 | Autonomous cleanup | Recognise when an item is no longer in use and clear it. |
| 4 | Update the table setup by voice | Say “Leave my cup here” to change what should stay. |
| 5 | Spoken replies | The assistant asks “Are you done with this?” when it needs clarification. |

Focus on making Tier 1 repeatable. Tiers 2–5 are stretch goals.

[Demo script and Q&A](submission.md#three-minute-pitch) · [Day plan](plan.md) · [Robot setup](setup.md#our-robot)
