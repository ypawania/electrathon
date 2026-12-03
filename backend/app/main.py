"""FastAPI REST and WebSocket ground station."""
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .api import route
from .service import ROOT, from_environment


def create_app(service=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.race = service or from_environment()
        app.state.race.start()
        try:
            yield
        finally:
            app.state.race.close()

    app = FastAPI(title="EV Race Telemetry", version="1.0", lifespan=lifespan)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"])
    async def request_api(rest: str, request: Request):
        body = None
        if request.method == "POST":
            if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
                return JSONResponse({"detail": "Expected application/json"}, status_code=415)
            try:
                body = await request.json()
            except ValueError:
                return JSONResponse({"detail": "Expected a JSON request"}, status_code=400)
        status, media, data = await asyncio.to_thread(route, request.app.state.race, request.method,
                                                       "/api/" + rest, body, request.query_params)
        if media == "text/csv":
            return Response(data, status, media_type=media,
                            headers={"Content-Disposition": "attachment; filename=telemetry.csv"})
        return JSONResponse(data, status_code=status)

    @app.websocket("/ws")
    async def stream(connection: WebSocket):
        origin = connection.headers.get("origin")
        host = connection.headers.get("host")
        if origin and origin not in {f"http://{host}", f"https://{host}"}:
            await connection.close(code=1008)
            return
        await connection.accept()
        try:
            while True:
                await connection.send_json(connection.app.state.race.snapshot())
                try:
                    message = await asyncio.wait_for(connection.receive(), timeout=.5)
                    if message["type"] == "websocket.disconnect":
                        break
                except TimeoutError:
                    pass
        except WebSocketDisconnect:
            pass

    frontend = ROOT / "frontend/dist"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="dashboard")
    return app


app = create_app()
