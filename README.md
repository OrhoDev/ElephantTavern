# ElephantTavern

![ElephantTavern](docs/media/elephanttavern-hero.png)

## What is ElephantTavern?

Local AI roleplay app. Your keys (or a model on your PC), your saves, on your machine. Talk with one character, or play in a world with places and a cast. There is a sample world if you just want to poke at it.

## Why ElephantTavern?

You know how this usually goes. Chat is fine for a while, then the model forgets the plot, mixes up names, loses track of who is in the room, sometimes where you even are. A lot of tools just dump old messages into the prompt and hope. That stops working, so it invents stuff, and the campaign gets weird.

Two things this is actually about:

**Memory.** Game state lives in a database, not only in the chat scrollback. Long campaigns stop depending on the model “still remembering.”

**Authoring and depth.** Worlds, characters, places, lore are normal files. Edit them in the app or on disk. Stay in a simple one-on-one, or build something denser with cast, locations, and rules that stick. The point of the engine is that depth has somewhere to live.

## Coming from a simpler chat?

You can play it simple. Setup, pick someone, Talk. No world, no Studio, just chat with memory under it.

If you already live in SillyTavern, that is the useful part: bring cards and chats over (PNG/JSON, folder import, the usual mess). Other imports later. Once it is in, keep it as Talk, or grow it into a world when you feel like it.

## How does ElephantTavern work?

Python engine, React UI, SQLite on disk, packaged as a desktop app. Same path for Talk and world Play. Models propose and narrate; the code validates and commits. You bring the chat model. The installer only ships a small local embedder for memory search.

**Decided.** After the model writes a beat, a lighter follow-up (the analyst) may propose what changed. Quiet turns skip that. Python accepts, rewrites, or drops those proposals. Narration is never the authority.

**Stored.** What stuck lands in SQLite on your machine: inventory, place, relations, the durable stuff. Chat scrollback is still there for recent turns, but the scoreboard is the database.

**Pulled.** Next turn the app puts current live state into the prompt first. Older play memory gets searched when it looks relevant (keyword + the local embedder) and only then injected. So a sword from three hours ago is already gone in the sheet, and an older beat only comes back if retrieval actually finds it.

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
