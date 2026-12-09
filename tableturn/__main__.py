"""Allow `python -m tableturn` to honor HOST and PORT from Settings / environment."""

import uvicorn

from .settings import Settings

if __name__ == "__main__":
    cfg = Settings()
    uvicorn.run("tableturn.app:app", host=cfg.host, port=cfg.port)
