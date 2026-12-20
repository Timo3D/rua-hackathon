# Table-cleaning assistant submission

Everything is due at **5 PM sharp**, and a submission in the wrong format may be voided. Aim to submit at 4:45 PM. Fill in the links here as they exist.

| Item | Link | Owner | Done |
|---|---|---|---|
| GitHub repo (public) | | Story lead | [ ] |
| YouTube video (public, ≤ 1 min) | | Story lead | [ ] |
| LinkedIn post | | Story lead | [ ] |
| X post | | Story lead | [ ] |
| Organisers' form | | Story lead | [ ] |

## Before 4:45 PM

- [ ] **One-liner on the team's background,** for example: "Four [school or company] engineers in [fields] who had never [X] before today."
- [ ] **Repo public.** The README has:
  - the one-line pitch, the video link and a photo of the setup
  - how RUA and OpenAI fit together, how to run it, and the team
  - the line "Built at the Hebbian Robotics x OpenAI Physical AI Hackathon"
- [ ] **No secrets.** `.env` is gitignored, and no key or token appears anywhere in the history. Rotate any key that leaked. Run `scripts/check-secrets.sh`.
- [ ] **Video on YouTube, Public,** uploaded by 4:15 PM. Open it in a private window to check it plays.
- [ ] **LinkedIn and X posts** with the narrative and the video. Tag Hebbian Robotics (@hbr_pbc on X) and OpenAI.
- [ ] **Every link submitted** on the form, then each one opened from a phone.

## The 60-second video

| Seconds | Show |
|---|---|
| 0–5 | Show the arm placing the extra item in the tray while the other item stays put. |
| 5–15 | Show the reference photo beside the table. Ask “Which item would you clear?” |
| 15–45 | Show a real cleanup run. Highlight the spot the model chose and label any speed-up. |
| 45–55 | Show how OpenAI selects a spot and RUA moves the SO-101 to the taught poses. |
| 55–60 | Team names and the repo link |

## The post (under 200 words)

1. The problem.
2. What we built.
3. How RUA and the OpenAI model split the work.
4. The constraint we worked around.
5. Report successful cleanups out of total cleanup attempts from [logs/runs.csv](../logs/runs.csv). Exclude hardware checks.
6. What's next.

Attach the video natively.

> What would you leave on my desk if I asked you to tidy it? Our table-cleaning assistant starts with a photo of the setup I want to keep. The goal is to move the extra item into a tray without disturbing the one I still need.

## Three-minute pitch

*6 PM finals. Rehearse twice between 5 and 6 PM. This draft assumes a reference photo, one item to clear and one to leave in place. Match the narration to the demonstrated build and queue the backup video.*

### What belongs on this table?

**0:00–0:20** · *Open on the real table. Point to the two items, then reveal the reference photo.*

> If I ask you to clear this table, which of these two things would you take away? You'd probably ask me what I'm still using. So we gave our robot a way to see the answer.

### Live demo

**0:20–1:30** · *Show the photo beside the live view. Give the audience a moment to spot the difference.*

> On the left is a photo of my desk, ready for work. On the right is the desk right now. I want it back the way it was in the photo.
>
> Watch the item that's in both pictures. That's the one I still need. The arm has to clear the extra item without disturbing it.

*The human driver starts the run. Let the audience watch the pick and placement. If the run stalls, switch to the recorded run and say so.*

> Now compare the table with the photo. Did the extra item make it to the tray? Did the other one stay put? That's how we score each attempt.

### How it works

**1:30–2:15** · *Show one diagram of the proposed workflow.*

```mermaid
flowchart LR
    A[Reference photo] --> C[OpenAI selects the item]
    B[Camera view] --> C
    C --> D[RUA runs a taught motion]
    D --> E[SO-101 moves the item]
    E --> F[Check the result]
```

> Spotting the extra item is one problem. Getting a gripper around it is another. A small shift in the camera can throw off a reach even when the model identifies the right object.
>
> So we give the OpenAI model a choice between marked spots on the table. We teach the arm how to reach each spot by hand. Once the model picks a spot, Hebbian's RUA runs the corresponding motion on the SO-101. Then we look at the table again to see what actually moved.

### Reliability

**2:15–2:45** · *Use only cleanup attempts from [the run log](../logs/runs.csv). If there are no repeat runs, describe the single attempt the audience saw.*

> We cleared the right item and left the other one in place on **[successes] of [attempts]** runs. The hardest part was **[observed problem]**. Our demo uses marked positions. Next, we'd move the objects a little between runs and measure how often the arm still gets both parts right.

### Future work

**2:45–3:00** · *Return to the table and point to the item that stayed in place.*

> A photo tells the robot how I like my desk. Next, I want to point to an item or say “I'm still using that” and keep working while it tidies up.

### Judge Q&A

*Allow two minutes for questions.*

| Question | Our answer |
|---|---|
| What happens when it fails? | The driver stops the run, checks the scene and logs the failure. Moving the wrong item counts as a miss even if the arm finishes its motion. |
| Why use an LLM instead of a script? | A script can repeat the pick. The model's job is to decide which pick fits the photo. A useful next test is to change only the reference photo and see whether the choice changes. |
| What did RUA give you? | One interface for reading the camera and arm state, running a motion and checking how the arm finished. |
| What would you build with another week? | Let someone point to the item they want cleared while they work. Then measure how often the arm selects and moves the intended item. |
| What if both items belong on the table? | If the table already matches the reference photo, the correct action is to leave everything in place. |
| How would you handle a change of mind? | The [later tiers](ideas.md#feature-tiers) let someone update the table setup by voice and let the assistant ask before clearing an uncertain item. |
