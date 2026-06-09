
---

### Table of Contents
1. **Installation & Prerequisites**
2. **Environment Configuration**
3. **Standard Stateful Chat Session**
4. **Streaming Responses (Real-time Typing Effect)**
5. **Handling Safety & Generation Parameters**
6. **Structured Output (Parsing Dialogue, Mood, and Actions as JSON)**
7. **Complete Runnable CLI Roleplay App**

---

### 1. Installation & Prerequisites

To begin, install the modern, unified Google Gen AI SDK along with Pydantic (which is used to manage structured data):

```bash
pip install google-genai pydantic
```

*Note: If you have the legacy library `google-generativeai` installed, it is recommended to transition to the unified `google-genai` package for updated models and features.*

---

### 2. Environment Configuration

To prevent exposing API keys in your code, save your Gemini API key as an environment variable.

* **macOS/Linux:**
  ```bash
  export GEMINI_API_KEY="your-api-key-here"
  ```
* **Windows (Command Prompt):**
  ```cmd
  set GEMINI_API_KEY="your-api-key-here"
  ```
* **Windows (PowerShell):**
  ```powershell
  $env:GEMINI_API_KEY="your-api-key-here"
  ```

---

### 3. Standard Stateful Chat Session

A roleplay experience requires the model to remember what has already been said. Using `client.chats.create()` creates a session that manages conversation history automatically.

We will use `gemini-2.5-flash` (or `gemini-3.5-flash` depending on your account preferences) because it is fast and cost-effective.

```python
from google import genai
from google.genai import types

# The client automatically picks up the GEMINI_API_KEY environment variable
client = genai.Client()

# System Instructions anchor the character's persona
system_instruction = (
    "You are a grumpy tavern-keeper named Barnaby. "
    "You speak bluntly, clean mugs constantly, and complain about the local goblins."
)

# Start the chat session
chat = client.chats.create(
    model="gemini-2.5-flash",
    config=types.GenerateContentConfig(
        system_instruction=system_instruction,
    )
)

# Send a message to start the exchange
response = chat.send_message("What drinks do you have?")
print(response.text)
```

---

### 4. Streaming Responses

In a chat application, waiting for the model to finish generating a long response before displaying it can feel slow. Streaming outputs the text token-by-token as it is generated.

To stream responses in a conversation, replace `chat.send_message` with `chat.send_message_stream`:

```python
from google import genai

client = genai.Client()

# Initialize your chat session (config omitted for brevity)
chat = client.chats.create(model="gemini-2.5-flash")

# Stream the output
response_stream = chat.send_message_stream("Tell me a short local rumor.")

for chunk in response_stream:
    # Print each word/token as it arrives without line breaks
    print(chunk.text, end="", flush=True)
print() # Print a final newline
```

---

### 5. Handling Safety & Generation Parameters

Creative writing can sometimes run into default content filters (e.g., describing a fantasy duel can get flagged as violent). You can lower these guardrails and adjust temperature settings using `GenerateContentConfig`.

```python
from google import genai
from google.genai import types

client = genai.Client()

# Configure parameters
config = types.GenerateContentConfig(
    system_instruction="You are a brave warrior.",
    # Temperature controls creativity (higher = more unpredictable, lower = more logical)
    temperature=0.85, 
    # Stop generation if dialogue runs too long
    max_output_tokens=300, 
    # Tweak safety thresholds to allow fantasy combat elements
    safety_settings=[
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
            threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
            threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        )
    ]
)

chat = client.chats.create(
    model="gemini-2.5-flash",
    config=config
)
```

---

### 6. Structured Output (Parsing to JSON)

For a fully-fledged game, you may need more than just raw text. You might want the AI to return its spoken dialogue, physical actions, and current mood separately to update your application UI.

Using Pydantic, you can enforce that Gemini returns valid JSON matching a specific schema:

```python
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

# Define the data structure you want back
class RoleplayFrame(BaseModel):
    dialogue: str = Field(description="What the character says out loud.")
    actions: str = Field(description="The character's physical movements, described in third person. e.g., '*shuffles cards*'.")
    mood: str = Field(description="A single word describing the character's emotional state, e.g., 'annoyed', 'cheerful'.")

client = genai.Client()

prompt = "I place a gold coin on the counter and ask for your strongest ale."

response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents=prompt,
    config=types.GenerateContentConfig(
        system_instruction="You are Barnaby, a grumpy tavern-keeper.",
        response_mime_type="application/json",
        response_schema=RoleplayFrame, # Enforce the schema
    ),
)

# Parse the typed output
parsed_data: RoleplayFrame = response.parsed

print(f"[{parsed_data.mood.upper()}]")
print(f"Action: {parsed_data.actions}")
print(f"Speech: \"{parsed_data.dialogue}\"")
```

---

### 7. Complete Runnable CLI Roleplay App

Here is a fully assembled script that runs in your terminal, handles continuous conversational history, utilizes a custom persona, and streams responses back to you.

```python
import sys
from google import genai
from google.genai import types

def start_roleplay():
    # 1. Initialize the Client
    try:
        client = genai.Client()
    except Exception as e:
        print(f"Error initializing client. Did you set GEMINI_API_KEY? Detail: {e}")
        return

    # 2. Define the Custom Persona
    persona = (
        "You are Gideon, an ancient iron golem who was programmed to protect a ruined temple. "
        "Your joints squeak, you speak slowly and deeply, and you are intensely loyal. "
        "Your dialogue should contain sound effects in brackets, like [creak] or [whir]. "
        "Keep your spoken lines short and impact-focused."
    )

    # 3. Configure Parameters & Safety Settings
    config = types.GenerateContentConfig(
        system_instruction=persona,
        temperature=0.75,
        safety_settings=[
            types.SafetySetting(
                category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
                threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
            )
        ]
    )

    # 4. Create the Chat Session
    chat = client.chats.create(
        model="gemini-2.5-flash",
        config=config
    )

    print("==================================================")
    print("      Gideon the Iron Golem - Interactive RP     ")
    print("      (Type 'exit' or 'quit' to end the game)    ")
    print("==================================================")
    print("\nGideon is standing motionless in front of a stone archway...")

    # 5. Execution loop
    while True:
        try:
            user_input = input("\nYou: ")
            if user_input.strip().lower() in ['exit', 'quit']:
                print("Exiting roleplay session. Goodbye!")
                break
            
            if not user_input.strip():
                continue

            print("\nGideon: ", end="")
            
            # Send the message stream
            response_stream = chat.send_message_stream(user_input)
            
            for chunk in response_stream:
                print(chunk.text, end="", flush=True)
            print() # End response with a new line
            
        except KeyboardInterrupt:
            print("\nExiting...")
            break
        except Exception as e:
            print(f"\nAn error occurred: {e}")

if __name__ == "__main__":
    start_roleplay()
```