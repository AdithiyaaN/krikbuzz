import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.dependencies import AdminUser
from app.api.routes.matches import _lookup_match
from app.schemas.matches import SimulatorStartResponse
from app.simulator import simulator_controller_active

router = APIRouter(prefix="/admin/simulator", tags=["simulator administration"])
match_simulator_router = APIRouter(tags=["simulator administration"])
BACKEND_DIR = Path(__file__).resolve().parents[3]


def _request_simulator_start(request: Request) -> SimulatorStartResponse:
    if simulator_controller_active(request.app.state.engine):
        return SimulatorStartResponse(status="already_running")
    subprocess.Popen(
        [sys.executable, "-m", "app.simulator", "run"],
        cwd=BACKEND_DIR,
        stdin=subprocess.DEVNULL,
        stdout=None,
        stderr=None,
        start_new_session=True,
        close_fds=True,
    )
    return SimulatorStartResponse(status="start_requested")


@router.post("/start", response_model=SimulatorStartResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_simulator(_admin: AdminUser, request: Request) -> SimulatorStartResponse:
    def operation():
        return _request_simulator_start(request)

    return await request.app.state.database.run(operation)


@match_simulator_router.post(
    "/matches/{match_id}/simulate",
    response_model=SimulatorStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def simulate_match(
    match_id: str,
    _admin: AdminUser,
    request: Request,
) -> SimulatorStartResponse:
    def operation(db: Session):
        match = _lookup_match(db, match_id)
        if match.slug != "demo":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The simulator only supports the demo match",
            )
        db.close()
        return _request_simulator_start(request)

    return await request.app.state.database.session(operation)
