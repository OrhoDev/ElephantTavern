# ElephantTavern

![ElephantTavern](docs/media/elephanttavern-hero.png)

## What is ElephantTavern?

Local AI roleplay app. Your keys (or a model on your PC), your saves, on your machine. Talk with one character, or play in a world with places and a cast. There is a sample world if you just want to poke at it.

## Why ElephantTavern?

You know how this usually goes. Chat is fine for a while, then the model forgets the plot, mixes up names, loses track of who is in the room, sometimes where you even are. A lot of tools just dump old messages into the prompt and hope. That stops working, so it invents stuff, and the campaign gets weird.

Two things this is actually about:

**Memory.** The model still writes the scene. After that, a smaller pass reads what happened and parks the real game state in a database on your machine. Next turn starts from that, not from vibes. Drop a sword three hours ago and it is already gone before the model writes again. Narration can still be fun. Keeping score is not left to the model's memory alone.

**Authoring and depth.** Worlds, characters, places, lore are normal files. Edit them in the app or on disk. Stay in a simple one-on-one, or build something denser with cast, locations, and rules that stick. The point of the engine is that depth has somewhere to live.

## Coming from a simpler chat?

You can play it simple. Setup, pick someone, Talk. No world, no Studio, just chat with memory under it.

If you already live in SillyTavern, that is the useful part: bring cards and chats over (PNG/JSON, folder import, the usual mess). Other imports later. Once it is in, keep it as Talk, or grow it into a world when you feel like it.

## How does ElephantTavern work?

Each turn the model writes the scene. A lighter follow-up reads that beat and proposes what changed. Python decides what actually sticks, then writes it into local SQLite. Next turn the app builds the prompt from that live state, not from whatever the model vaguely remembers. Same idea for Talk and for world Play.

Under the hood it is a Python engine with a React UI, packaged as a desktop app. You bring the chat model. The installer only ships a small local embedder for memory search.

## How to get started?

Latest release: [Releases](https://github.com/OrhoDev/OrhoRPEngine/releases)

Or from source:

```bash
git clone https://github.com/OrhoDev/OrhoRPEngine.git
cd OrhoRPEngine
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
npm run setup
copy .env.example .env   # put a key in here
npm start
```

More: [Installer](docs/INSTALLER.md), [User guide](docs/USER_GUIDE.md)

## License

[MIT](LICENSE)
