import os

files = [
    'frontend/src/styles/layout.css',
    'frontend/src/styles/components.css',
    'frontend/src/studio/studio.css',
    'frontend/src/components/play/chat.css',
    'frontend/src/components/nav/forge.css',
    'frontend/src/home/home.css'
]

for file_path in files:
    full_path = os.path.join(os.getcwd(), file_path)
    if os.path.exists(full_path):
        with open(full_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        new_content = content.replace('text-transform: uppercase', 'text-transform: none')
        new_content = new_content.replace('text-transform:uppercase', 'text-transform: none')
        
        with open(full_path, 'w', encoding='utf-8') as f:
            f.write(new_content)
        print(f"Updated {file_path}")
    else:
        print(f"File not found: {file_path}")
