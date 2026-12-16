import uvicorn
from fastapi import FastAPI

app = FastAPI(title="Sentinel MCP")





def main() -> None:
    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
