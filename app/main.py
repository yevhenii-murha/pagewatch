from fastapi import FastAPI

app = FastAPI(title="Pagewatch")


@app.get("/health")
async def health():
    return {"status": "ok"}
