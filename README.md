# ElephantTavern

![ElephantTavern](docs/media/elephanttavern-hero.png)

AI roleplay that actually remembers what happened.

If you have done this for a while you know how it goes. The chat is fine for a stretch, then the model starts forgetting the plot, mixing up names, losing track of who is even in the room, sometimes where you are. Putting it on your own machine with your own keys helps a lot, but a long campaign can still fall apart the same way, because most tools just shove as much old chat as they can into the prompt and hope the model keeps it straight. Eventually it does not, so it makes stuff up, and the story gets weird.

ElephantTavern is a local app for that problem. You use your own keys or a model running on your PC, you can bring over character cards you already have, and you either talk with one person or play in a world with places and a cast. What's different is the memory. The model still writes the scene. After that, a smaller pass reads what happened and writes the real game state into a database on your machine. Next turn the app reads that database first and puts the current state into the prompt, so if you dropped a sword three hours ago it is already gone before the model starts writing again. The writing can still be creative. The scorekeeping is just not left up to the model's memory alone.

Keys and saves stay on your computer. There is a sample world in the app if you want to try it without making anything yourself.

## Get started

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
