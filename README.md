# ElephantTavern

AI roleplay that remembers what happened.

Most AI chats forget the plot after a while — who is in the room, what you own, where you are. ElephantTavern is a local app for long roleplay. You bring your own model keys (or run Ollama). The model writes the scene; the app saves the facts in a database and feeds them back on the next turn.

You can Talk with one character, or Play in a world with places and a cast. SillyTavern cards import if you already have them. Keys and saves stay on your computer.

## Get started

Download the latest release from [Releases](https://github.com/OrhoDev/OrhoRPEngine/releases), or run from source:

```bash
git clone https://github.com/OrhoDev/OrhoRPEngine.git
cd OrhoRPEngine
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
npm run setup
copy .env.example .env   # add a key
npm start
```

More detail: [docs/INSTALLER.md](docs/INSTALLER.md), [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

## License

[MIT](LICENSE).
