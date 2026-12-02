# newsreel: agent guide

You are helping someone make a short launch film (about 60-90 s) for their product. The film is cut entirely from
public-domain archive footage (1930s-60s educational and industrial films), with one narrator, a quiet music bed
and subtitles. It's delivered as a 16:9 cut for X and a 9:16 cut for Reels, Shorts and TikTok, together with captions, a reel
cover and an X thumbnail.

This guide works with any model and any harness: Claude Code, Codex, Cursor, Gemini CLI, Copilot, opencode, or a person at a
terminal. `newsreel.py` does every mechanical step. You do the judging: write the script, look at the frames, pick the
shots and check the result. Run `python newsreel.py -h` to see the commands.

## Ground rules

- **Ask, don't assume, at the four checkpoints marked ASK below.** Use your harness's question tool if it has one,
  for example a multiple-choice prompt. Otherwise ask in plain chat and wait for the answer.
- **Never post, publish or upload anything.** Deliver files and drafts only. The user posts them.
- **Keys stay secret.** API keys belong in the environment or in the project's `.env`, which `init` gitignores. Never print
  them, never commit them, and never paste one into chat.
- **Public domain only.** The default search only returns Prelinger items marked public domain. Record every film you use
  (title, year, archive.org URL), so the credits are honest.
- **Be polite to archive.org.** The CLI already sends a real User-Agent, runs at most 3 requests at a time and backs
  off on 429. Don't bypass it with your own download loops.
- **Look at the pictures.** The CLI writes contact sheets, strips and grids as JPGs. Open them and look before you pick.
  If you can't see images, ask the user to pick from the sheets.

## 0. Set up

```sh
python newsreel.py doctor          # ffmpeg, ffprobe, Pillow (required); raea, earshot (optional)
python newsreel.py init myfilm     # myfilm/film.json + .gitignore
```

## 1. ASK: the brief

Ask the user for:

- what the product is;
- who it's for;
- the one thing a viewer should believe after watching;
- 2-4 true facts or numbers;
- the link and the call to action ("pip install x", "link in bio");
- where it will be posted.

If they give you a repo, read its README and fill in what you can, then confirm it with them. Put product and link into `film.json`.

## 2. Script

Write 11-14 lines into `film.json` → `lines`. Each line is one shot of 4-8 s of speech. Read
[guides/script.md](guides/script.md) first. In short:

- Line 1 is the hook. It has to land in under 2 s and be clear and curious at the same time.
- Re-hook every 2-3 lines.
- Lean on the old footage: the film's joke and its point are that old machines and offices stand in for a modern product.
- Each line gets `terms`: 3-5 archive subject words someone could have filmed in 1930-1970, such as "filing",
  "typewriter", "electronic computer", "assembly line" or "library". Leave out modern words.
- Optional `say`, for how the line should be pronounced when that differs from the subtitle. Optional `direction`, a
  delivery note such as "slowly, like an old archival recording".

Then **de-AI the script**. Check every line against Wikipedia's
[Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing) list. The ones that show up most
in scripts:

- em dashes;
- rule-of-three lists;
- "it's not X, it's Y";
- inflated words like "revolutionary", "seamless" or "game-changing";
- a closing line built to be quoted.

[guides/script.md](guides/script.md) has the full checklist. If your harness has writing skills installed (for example
`viral-video-writing`, `viral-copywriting`, `humanizer`, or a skill for the user's own voice), load them and follow
them too.

**ASK:** show the user the script as a numbered list and get their approval before spending anything on voice or
downloads.

## 3. Voice

**ASK: how should it be voiced?** Offer these options, recommended first:

| Option | Needs | Notes |
| --- | --- | --- |
| ElevenLabs | `ELEVENLABS_API_KEY` | best narration; supports delivery tags like "[calm, unhurried]"; model `eleven_v4` |
| Vercel AI Gateway | `AI_GATEWAY_API_KEY` | one key for ElevenLabs or OpenAI voices (model `elevenlabs/eleven-v4`, `openai/...`) |
| OpenAI TTS | `OPENAI_API_KEY` | 13 fixed voices; `direction` becomes its `instructions` |
| Record it yourself | a microphone | save each line as `data/vo/01.mp3`, `02.mp3`, … |

Then **show them voices to choose from. Don't pick for them.**

```sh
python newsreel.py voices --provider elevenlabs --grep narrat   # id, name, gender/age/accent, preview url
python newsreel.py audition VOICE1,VOICE2,VOICE3,VOICE4 --line 1 --provider elevenlabs
```

1. Shortlist 3-4 voices that fit the film. For a retro film that's usually a warm, older or "documentary" voice.
   Offer one unexpected pick as well.
2. Run `audition`, which renders the hook line in each voice to `data/audition/*.mp3`.
3. Give the user the file paths and the preview URLs so they can listen.
4. **ASK** which voice they want, and whether they'd like a different delivery (calmer, faster, warmer).
5. Write the choice into `film.json` → `voice` (provider, voice, model, direction).

```sh
python newsreel.py tts             # data/vo/NN.mp3; --lines 3 7 --force to redo single lines
```

Listen-check by duration: a line that came out more than 1.5× longer or shorter than its neighbours of similar length
usually means a misread, so redo it. If `earshot` is installed, you can judge the takes properly with
`earshot describe` and `earshot measure` before telling the user anything about how they sound.

## 4. B-roll

```sh
python newsreel.py search                  # data/candidates.json + top items per line
python newsreel.py sheets ITEM1 ITEM2 ...  # data/sheets/ITEM.jpg, thumbnails labelled ~seconds
python newsreel.py still ITEM 123.0        # check an exact moment
```

1. For each line, pick a film and a moment that shows the line literally or as a deadpan visual joke. Prefer one
   film per line, and avoid using the same film twice in a row.
2. Record the picks in `film.json` → `shots` as `{"01A": {"line": 1, "id": "ITEM", "t": 123.0}}`. A line can have
   more than one shot (`02A`, `02B`, …).
3. Run `python newsreel.py frames` and look at `data/frames-grid.jpg` to check every pick against its line.
4. Run `python newsreel.py windows`. It pulls a 28 s window around each pick, starting 12 s before the moment, and
   prints the shot bounds. It also detects burned-in bars and writes a 2 fps strip with timestamps in
   `data/strips/LAB.jpg`.
5. Write the plan, the in and out points inside each window in seconds:
   `"plan": {"1": [["01A", 10.0, 17.5]], "2": [["02A", 9.2, 13.4], ["02B", 9.0, 12.7]]}`. Keep each clip inside one
   shot and don't cut through a dissolve.
6. Run `python newsreel.py check-plan` and fix every line marked `SHORT` or `cut!`. `SHORT` means the clips are shorter
   than the voice. `cut!` means a hard cut falls inside a clip.
7. Run `python newsreel.py clips`. It writes clean 1920x1080 24 fps clips with the bars cropped and the gate edges
   inset.

## 5. Music

**ASK** whether they want music. If they do, find a CC0 or public-domain recording, which is copyright-safe. The
Musopen collections on archive.org are a good source (Chopin, Satie, Debussy). Avoid "copyright free" YouTube rips.
Set it in `film.json`:

```json
"music": {"url": "https://archive.org/download/ITEM/FILE.mp3", "credit": "composer, piece, performer, licence, URL",
          "gain_db": -19, "start": 0}
```

`-19 dB` sits under the narration. Instagram's content ID can still flag a public-domain piece because of other
recordings of it. If that happens, dispute it with the archive.org link.

## 6. Edit

```sh
python newsreel.py render              # deliver/film.mp4 (16:9) + deliver/film-vertical.mp4 (9:16)
python newsreel.py check deliver/film.mp4
```

`render` uses ffmpeg only. It lays out the clips in order, starts each voice line 6 frames into its shot, burns in the
subtitles, mixes in the music and fades it, normalises loudness in two passes to -14 LUFS / -1.5 dBTP, and encodes
with x264 `-tune film -aq-mode 3` (that setting keeps grainy dark archive footage from blotching).

- 16:9: subtitles sit at the bottom centre, clear of the player bar.
- 9:16: the picture is a 1080x1080 square at y 300, and the subtitles sit under it at y 1404. Both stay clear of the
  Reels buttons (210 px top, 310 px bottom, 60 px left, 84 px right).

Then **review it yourself**:

1. Pull stills at a few line starts (`ffmpeg -ss 12 -i deliver/film.mp4 -frames:v 1 x.png`) and look at them. Check
   that the subtitles are readable and nothing is cut off.
2. Watch, or have the user watch, the first 3 seconds. That's the hook.

Optional upgrades:

- **raea** ([raea.io](https://raea.io), the Render Anything Engine). `python newsreel.py raea` exports
  `edit/landscape.tsx`, `edit/vertical.tsx` and `edit/timeline.json` for a hand-tuned edit that's rendered on the GPU.
  Use `raea check FILE --platform reels` for a safe-area, contrast and reading-time audit.
- **earshot** ([github.com/Leonxlnx/earshot](https://github.com/Leonxlnx/earshot)), ears for an agent:
  - `earshot kit init` / `kit render` builds a small SFX kit (projector clatter, typewriter keys, relay clicks) to
    place on cuts under the voice;
  - `earshot critique deliver/film.mp4` scores the mix.
  - Quote its numbers instead of claiming how something sounds.

## 7. Package

1. **Captions.** Write them to `deliver/captions.md`, following [guides/captions.md](guides/captions.md):
   - an X main post with the link;
   - an X reply with the credits (films and years, the music and its licence);
   - a longer Instagram caption.
   Put the X posts in a file with `---` between them and run `python newsreel.py count FILE`: every post must be 280 or
   less (a URL counts as 23).
2. **Covers.** Pick the strongest still, usually line 1:

   ```sh
   python newsreel.py still clips/line01-1-01A.mp4 3.0 -o cover.png
   python newsreel.py cover cover.png --hook "your AI's|memory never|left the|server room." --kicker 1977 \
     --tagline "qenlo  ·  one file, no server" --focus 1180
   ```

   This makes `deliver/reel-cover.png` (1080x1920, with the text kept inside the 3:4 profile-grid crop) and
   `deliver/x-thumbnail.png` (1920x1080, picture on the right, hook on the left). `--focus` is the x position in the
   still that the 9:16 crop centres on. Look at both images.
3. **Shot list.** Write `deliver/shot-list.md` with each line, its film title, year, archive.org URL and the in and out
   points, plus the music credit.

**ASK:** show the user the deliverables. Tell them X may ignore a custom thumbnail on video posts and use a frame from
the video instead. Then stop. The user posts it.
