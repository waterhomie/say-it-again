# Interface motion and browser checks

## What to preserve

- Give immediate visual feedback on input. Let the next action interrupt a transition, including a swipe back to a draft. This follows [Apple’s guidance on fluid interactions](https://developer.apple.com/videos/play/wwdc2018/803/).
- Keep the mode switch mounted when the workspace changes so focus stays on the chosen button. The goal is the quiet navigation described in [Linear’s design refresh](https://linear.app/now/behind-the-latest-design-refresh).
- On phones, carry the illustration into the call screen. On desktop those elements sit on opposite sides of the page, so the layouts crossfade in place. [Airbnb’s Host Passport walkthrough](https://airbnb.tech/mobile/animations-bringing-the-host-passport-to-life-on-ios/) informed the decision to connect only related elements.
- Animate opacity and transforms for long-running effects. Check actual paint work with a browser trace, as recommended by [web.dev](https://web.dev/articles/animations-guide). Reduced motion skips decorative movement, including gesture displacement and smooth auto-scroll.

## Repeatable offline check

Run from the repository root with the backend dependencies and frontend packages installed. The optional browser check needs Node 20+, a Playwright module resolvable by Node and a local Chrome installation. Set `PYTHON` to select the backend interpreter or `CHROME_CHANNEL` to select another installed Playwright Chromium channel. When using a separately installed Playwright, set `NODE_PATH` to the parent directory containing its `playwright` package.

```powershell
$env:VITE_API_BASE = ''
$env:VITE_COACH_ENABLED = 'true'
pnpm --dir frontend run build
node scripts/check_ui_motion.cjs
```

The script runs a temporary [fake backend](../scripts/run_fake_backend.py) on loopback, uses fresh browser contexts, blocks external requests and stops its own server. It exercises desktop (1440 × 900), phone (393 × 852) and reduced-motion phone (375 × 667). The fixture uses typed answers and silent audio. A passing run checks these interactions.

1. Delay a new illustration. The old one stays visible and the start button holds its position. Keyboard focus follows the user between modes and within settings.
2. Interrupt a Coach reply while reading earlier messages. Retry once, preserve the next draft and restore selected text after closing help.
3. Hold back the rest of a streamed Part 2 review while selecting text partway down the answer. The original paragraph and selection stay in place. A reader at the top still sees the completed edits by default.
4. From a Part 1 draft, open and close the previous review with touch or trackpad input. Restore the text, selection and focus without submitting another answer.

For the standard offline suite see [local checks](RUN_LOCAL.md). The optional browser run is separate so a regular build does not need a browser.

## Measurements on 2026-12-30

The comparison uses two production builds on the same Windows machine, before and after the motion changes. Each measurement uses a fresh headless Chrome context. Phone sizes are emulated. The figures describe these samples only.

| Scenario | Desktop before → after | Phone before → after |
| --- | ---: | ---: |
| Missing artwork during a Part 2 switch, 330 ms extra image delay | 364 → 0 ms | 346 → 0 ms |
| Missing artwork when entering Coach, same delay | 357 → 0 ms | 352 → 0 ms |
| Browser layouts while typing 44 characters in a long Coach chat | 135 → 47 | 134 → 46 |
| Chrome trace paint events during 2.17 s of recording | 722 → 4 | 720 → 4 |
| Vertical displacement of the first answer line, quick hint → completed review with edits | 110 → 0 px | 137 → 0 px |

- Artwork times cover the interval between the first and last sampled empty frame. Keeping the prior artwork visible does not reduce image transfer time.
- The typing run used a 29-message thread, a threefold CPU slowdown and a 14 ms key delay. Each draft update still goes to session storage. The recording run used a synthetic audio track and traced Chrome paint events. Battery use, frame rate and recognition quality require separate measurements.
- The review comparison used a separate controlled stream before and after reserving the view controls. When the final review dropped the provisional correction entirely, the small phone's reading position moved by 122 px in the intermediate build and by 0–1 px in the follow-up runs. The final layout can still change above the reader.
- A separate interruption test reversed Coach auto-scroll close to the bottom, partway through the movement and via a wheel event. It checked the reading position after the next reply. Ten of 21 attempts originally jumped back to the bottom. After tracking scroll direction, all 42 attempts across two runs stayed in place.
- An uninterrupted two-minute Part 2 recording stopped once after 120.008 seconds, released the track and produced one transcription and one answer request. Repeat on a real phone with its on-screen keyboard, backgrounding and microphone permissions before drawing device-specific conclusions.

## Live services

Time to a first hint and time to a complete review are separate. The provisional check runs only on eligible Practice submissions. For the new typed pattern, a sentence starting with “I very like listening…” can show “really like” before the full provider response. Speech, quoted examples and “I’m very like my dad” skip this rule. It does not score, save a new turn or substitute for a full review.

Each round used two synthetic typed Part 1 answers and one synthetic Coach conversation at the same time. The browser recorded the next animation frame after the relevant element appeared. Times start at Send. The second Practice answer already had an early subject–verb agreement hint.

| Trial | First hint for “I very like…” | First hint for “It help…” | Final reviews, same order | Coach reply |
| --- | ---: | ---: | ---: | ---: |
| Before adding the typed hint | 3,759 ms | 78 ms | 5.04 s / 5.05 s | 1.39 s |
| After adding the hint | 67 ms | 75 ms | 11.38 s / 2.42 s | 2.34 s |
| After stabilising the reading position | 80 ms | 86 ms | 6.74 s / 2.49 s | 2.38 s |

All six Practice responses included a correction, a Natural Version and the checked detail. All three Coach drafts survived their pending replies. These checks establish delivery on these samples. Full response times still varied, and keyword checks alone cannot grade naturalness or guarantee that every detail survived.

See [voice routing and concurrent sessions](CONCURRENCY.md) for the five-session live run, local transcription, provider errors and limits.
