# Fill these values in your own PowerShell session. Do not commit real keys.
$env:UNITLAB_BASE_URL = "https://YOUR_API_HOST/v1"
$env:UNITLAB_MODEL = "YOUR_MODEL_NAME"
$env:UNITLAB_API_KEY = "YOUR_API_KEY"
# Then run (Docker runner image must be built first):
# python -m unitlab generate examples/subjects.py --function clamp --provider api --backend docker --output runs/api-demo
