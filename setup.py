import os

folders = [
    "emails",
    "attachments",
    "database",
    "logs",
    "output",
    "chromadb"
]

files = [
    "app.py",
    "config.py",
    "extractor.py",
    "metadata.py",
    "database.py",
    "models.py",
    "watcher.py",
    "utils.py",
    "requirements.txt",
    "README.md"
]

for folder in folders:
    os.makedirs(folder, exist_ok=True)

for file in files:
    open(file, "a").close()

print("Project structure created successfully!")