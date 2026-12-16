# ElephantTavern

![ElephantTavern](docs/media/elephanttavern-hero.png)

## What is ElephantTavern?

ElephantTavern is a local AI roleplay app. You use your own keys or a model running on your PC, you can bring over character cards you already have, and you either talk with one person or play in a world with places and a cast. Keys and saves stay on your computer, and there is a sample world in the app if you want to try it without making anything yourself.

## Why ElephantTavern?

If you have done AI roleplay for a while you know how it goes. The chat is fine for a stretch, then the model starts forgetting the plot, mixing up names, losing track of who is even in the room, and sometimes where you are. Most tools just shove as much old chat as they can into the prompt and hope the model keeps it straight. Eventually it does not, so it makes stuff up, and the story gets weird.

ElephantTavern is built around two things.

**Memory.** The model still writes the scene like usual. After that, a smaller pass reads what happened and writes the real game state into a database on your machine. On the next turn the app reads that database first and puts the current state into the prompt, so if you dropped a sword three hours ago it is already gone before the model starts writing again. The writing can still be creative; the scorekeeping is just not left up to the model's memory alone.

**Authoring and depth.** Worlds, characters, places, lore, and the rest are ordinary files you can edit in the app or on disk. You can keep a simple one-on-one chat, or build a denser campaign with cast, locations, and rules that actually stick. The engine is there so that depth has somewhere to live, not so the story gets boxed into a thin preset.

## Coming from a simpler chat?

You can still play it simply. Setup, pick a person, Talk. That is a normal one-on-one chat with the memory engine underneath; you do not have to open a world or touch Studio first.

More useful if you already have a library: you can bring SillyTavern cards and chats over (PNG/JSON, folder import, the usual pile). Other import paths are on the list for later. Once something is in, you can keep using it as a simple Talk, or grow it into a fuller world when you feel like it.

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

More detail: [Installer](docs/INSTALLER.md), [User guide](docs/USER_GUIDE.md)

## License

[MIT](LICENSE)
