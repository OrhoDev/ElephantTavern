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

Fair. ElephantTavern is denser on purpose. There is Setup, Talk, worlds, Deploy, and a bunch of optional systems you do not have to touch on day one. If you just want a box and a character, start with Talk after Setup, use the sample world when you are curious, and ignore Studio until you actually want to change something. You do not need to build a campaign to get the memory benefits. The depth is there when you want it; it is not a homework assignment before you can send a line.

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
