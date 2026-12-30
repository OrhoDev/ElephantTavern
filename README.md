<img src="docs/media/elephanttavern-hero.png" alt="ElephantTavern" width="720" height="271" />

## What is ElephantTavern?

ElephantTavern is a local AI roleplay application. You can use your own API keys or run a model locally, with your characters, worlds, and saves kept on your machine.

You can use it for a simple conversation with one character, or build a more involved setting with multiple characters, locations, and persistent world state. There's also a sample world included if you just want to see how it works.

## Why ElephantTavern?

The problem with most AI roleplay applications becomes apparent as conversations get longer. Characters get mixed up, details from earlier scenes disappear, and eventually you find yourself correcting things that should never have been forgotten in the first place.

Most applications try to solve this by keeping as much conversation history as possible in the prompt, occasionally summarizing older messages and hoping the model can piece everything together. That has its limits.

ElephantTavern separates the actual state of a campaign from the conversation used to narrate it. Inventory, relationships, locations, and other persistent information are tracked in a database rather than left for the model to reconstruct from old messages.

Worlds, characters, locations, and lore are also stored as ordinary files, editable either through the application or directly on disk. You can keep things as simple as a one-on-one conversation, or build something considerably more involved.

## Coming from a simpler chat?

You don't need any of the world-building features to get started. Set up a model, pick a character, and start talking. Talk handles the conversation and its persistent memory without requiring you to create a world or use the Studio.

Coming from SillyTavern? You can import existing PNG and JSON character cards, chats, and entire folders. Once imported, characters can be used in Talk or incorporated into a larger world whenever you want.

## How does ElephantTavern work?

The application uses a Python engine, React frontend, and SQLite database, packaged as a desktop application. Talk and world Play share the same underlying systems.

The language model handles narration and proposes changes to the world, but it doesn't control the actual game state. After a response, a lighter follow-up model (the analyst) can examine what happened and propose updates. The Python engine validates those proposals before committing anything to the database, and skips the process entirely when a turn doesn't change anything meaningful.

Persistent information such as inventory, location, and relationships is stored in SQLite. For each new turn, the current state is included in the prompt, while older events are retrieved separately when relevant using keyword search and a small local embedding model.

The conversation is still retained, but the model no longer has to rely on its ability to remember every detail from it.

## How to get started?

Download a desktop build from [Releases](https://github.com/OrhoDev/ElephantTavern/releases): Windows setup or the portable zip, or a macOS disk image. The app opens in your browser on this computer. See the [Installer guide](docs/INSTALLER.md).

You can also run from source. Python 3.10 or newer. The clone already includes the built UI, so Node.js is not required to play.

```bash
git clone https://github.com/OrhoDev/ElephantTavern.git
cd ElephantTavern
python scripts/start.py
```

Windows can also run `start.bat`. macOS and Linux can run `./start.sh`.

The browser opens on this computer. The Setup sheet connects OpenRouter with a sign-in, takes a key, or downloads a local model for you. Node.js 20.19+ is only needed if you change the frontend and rebuild with `python scripts/start.py --rebuild-ui`.

See the [Installer guide](docs/INSTALLER.md) and [User Guide](docs/USER_GUIDE.md) for more information.

Made by [Orhan Hrustemović](https://hrustemovic.com).

## License

MIT
