# newsreel

Turn your product into a 1950s newsreel.

`newsreel` is a workflow that any AI coding agent can follow (Claude Code, Codex, Cursor, Gemini CLI, Copilot, opencode,
or you at a terminal). It cuts a 60-90 second launch film from **public-domain archive footage**: Prelinger educational
and industrial films from the 1930s-60s, with one narrator, a quiet public-domain music bed and subtitles. You get:

- `film.mp4`: 16:9, for X;
- `film-vertical.mp4`: 9:16, for Reels, Shorts and TikTok, laid out clear of the platform buttons;
- `captions.md`: an X post (checked against 280), a credits reply, and an Instagram caption;
- `reel-cover.png` and `x-thumbnail.png`;
- `shot-list.md`: every film, year and archive.org link, so the credits are honest.

The joke and the point is that old machines and offices stand in for your modern product, which is funnier and more
memorable than another screen recording.

## How it works

1. **Script.** The agent interviews you, writes 11-14 lines (a hook, the villain, the turn, proof, honesty, a callback
   and a call to action), and strips them of [signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing).
   You approve it.
2. **Voice.** You choose ElevenLabs, OpenAI, the Vercel AI Gateway or your own recording. The agent renders the hook in
   3-4 voices so you can listen and pick.
3. **B-roll.** It searches archive.org for each line, reads contact sheets, picks moments, finds shot boundaries and
   burned-in bars, and cuts clean 1080p clips.
4. **Edit.** An ffmpeg render of both formats with the voice, subtitles, music at −19 dB, loudness at −14 LUFS, and an
   encode tuned for film grain. Optional: [raea](https://raea.io) for a hand-tuned GPU edit, and
   [earshot](https://github.com/Leonxlnx/earshot) for sound effects and a mix critique.
5. **Package.** It writes the captions, the cover and the thumbnail. **Nothing is ever posted for you.**

## Install

```sh
npx skills add a3ro-dev/newsreel
```

This works with Claude Code, Codex, Cursor, Gemini CLI, Copilot, opencode and the other agents
[skills](https://skills.sh) supports (`-g` installs it for your user, `-a claude-code` picks one agent). Then ask your
agent for "a newsreel launch film for my project".

You also need Python 3.9+, `pip install pillow`, and ffmpeg on your PATH.

## Other ways in


```sh
git clone https://github.com/a3ro-dev/newsreel
python newsreel/newsreel.py doctor
```

Then tell your agent:

> Read newsreel/AGENTS.md and make a newsreel launch film for my project.

**Clone into a skills folder.** The repo itself is the skill (`SKILL.md` at its root), so
`git clone https://github.com/a3ro-dev/newsreel ~/.claude/skills/newsreel` works too.

**By hand.** Every step is a command: `python newsreel.py -h`.

```sh
python newsreel.py init myfilm && cd myfilm      # edit film.json: lines + search terms
python ../newsreel.py search                     # archive.org candidates per line
python ../newsreel.py sheets ITEM_ID             # contact sheet to pick moments from
python ../newsreel.py frames && python ../newsreel.py windows
python ../newsreel.py check-plan && python ../newsreel.py clips
python ../newsreel.py voices --provider elevenlabs && python ../newsreel.py audition ID1,ID2,ID3
python ../newsreel.py tts && python ../newsreel.py render
python ../newsreel.py cover cover.png --hook "your hook|in lines" --kicker 1957
```

## Example

[`examples/qenlo/film.json`](examples/qenlo/film.json) is the complete project behind the launch film for
[qenlo](https://github.com/a3ro-dev/qenlo). It has 13 lines and 19 shots from 13 films made between 1936 and 1961.
Copy it into a folder, add your voice key, and run `windows`, `clips`, `tts` and `render` to rebuild that film.

## Keys

The CLI reads `ELEVENLABS_API_KEY`, `OPENAI_API_KEY` or `AI_GATEWAY_API_KEY` from the environment or from the project's
`.env`. `init` gitignores `.env`. Keys never leave the voice provider's request.

## Footage and music

- The default search only returns Prelinger Archives items marked public domain.
- Music should be CC0 or public domain. The Musopen collections on archive.org are a good source.
- Public domain is not legal advice. Check each item's licence field, which `sheets` prints.
- Be kind to archive.org: the CLI identifies itself, makes at most 3 requests at a time and backs off when asked.

## License

MIT
