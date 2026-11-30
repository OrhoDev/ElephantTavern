# ElephantTavern

AI roleplay that remembers what happened.

Long chats on Character.ai tend to lose the plot, the names, who is in the room and sometimes even where you are. Local frontends like SillyTavern give you your keys and your cards, which is a huge step, but long campaigns can still slide for the same reason. Most setups stuff as much history as they can into one prompt and hope the model holds it. Eventually context slips, details invent themselves, and the campaign gets wobbly.

ElephantTavern is a local AI roleplay engine built for that gap. If you are coming from Character.ai or SillyTavern, the day-to-day loop still feels familiar. You bring your own models, you can import the cards you already have, and the engine takes on more of the bookkeeping so a long story has somewhere solid to live.

## How it works

The main model's job is to write the scene. After it finishes, a lighter follow-up pass (the analyst) reads what happened and saves the hard facts to a local SQLite database: HP changes, item pickups, location moves, someone getting mad at you, and so on.

On the next turn the engine reads that database and puts the current state into the prompt. If you dropped a sword three hours ago, it is already gone from the record before the model starts writing again. You still get creative narration. Underneath it is closer to a tabletop sheet that keeps score.

You can open a **character DM** for a one-character story with the same memory engine, or open a **world** for a shared campaign with places, cast, lore, and optional occupancy. SillyTavern PNG/JSON cards import if you already have a library. Keys and saves stay on your machine.

## Features

- **Permanent play state.** Inventory, health, locations, and relationships persist across long chats. Actions have consequences that stick.
- **Worlds and character DMs.** Run a campaign pack with locations, cast, and abilities, or Talk with one character in a private world that still remembers.
- **Dynamic pacing.** Light social turns stay lean. When fights and rules matter, the engine applies costs, cooldowns, and checks.
- **Bring your own models.** OpenAI, Anthropic, Gemini, Groq, OpenRouter, or private offline play with Ollama.
- **SillyTavern library.** Import PNG/JSON cards, or a SillyTavern `data/<user>/` folder (people, chats, lore text, personas). Regex, instruct and context presets, World Info scripts, swipe history, and extensions stay behind and do not run.
- **Continuation.** Keep the scene moving without typing filler.
- **Edit in-app.** Worlds and characters are ordinary files you can change in the app or on disk.

A sample world ships with the app. After a key, Setup asks for your name and opens Talk with someone on the shelf. Crossing Gate remains a world chat you can open from the same sheet.

## Get started



### Installer (Windows / macOS)

Download the latest release from the [Releases page](https://github.com/OrhoDev/OrhoRPEngine/releases) (`ElephantTavern-Setup-x64.exe` or the matching macOS `.dmg`). Install the app. A Setup sheet asks for an OpenRouter key (recommended), another key, or Ollama on this PC, then your name and a person so Talk can start. More detail is in [docs/INSTALLER.md](docs/INSTALLER.md).

### Run from source

Requires Python 3.10+ and Node 18+.

```bash
git clone https://github.com/OrhoDev/OrhoRPEngine.git
cd OrhoRPEngine

python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
npm run setup

copy .env.example .env   # Windows
# cp .env.example .env   # macOS/Linux
# add at least one API key to .env

npm start
```

UI at [http://localhost:5173](http://localhost:5173), API at [http://127.0.0.1:8000](http://127.0.0.1:8000). Free-tier providers can use the preset under Settings / Models. A phone on the same Wi-Fi can pair from Settings / Phone. Keys stay on the PC. Leave Windows Firewall on.

## Why I built this

I started ElephantTavern in May as a small personal project consisting of Python, one JSON file, and a rough HTML UI, mostly so my own long roleplays would stop losing the plot. Keeping creativity in the model and lasting state in a database worked well enough that the project grew a real UI and an open-source release. If you are coming from Character.ai or SillyTavern and that memory wall is why you are here, you are exactly who this is for.

## Docs

Engineering: [Architecture](docs/architecture/AGENT_ARCHITECTURE.md), [Database](docs/architecture/DATABASE_AND_STATE.md), [AI path](docs/architecture/AI_INTERACTIONS.md).

Playing and writing: [User Guide](docs/USER_GUIDE.md), [Authoring](docs/AUTHORING_GUIDE.md), [Create a world](docs/CREATE_WORLD_GUIDE.md), [World bundles](docs/WORLD_BUNDLE_REFERENCE.md).

## License

[MIT](LICENSE). See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).