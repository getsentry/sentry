from typing import Any, NoReturn

import meteorjson as orjson
from emmett55 import response
from emmett_core.http.response import HTTPBytesResponse


def abort_with_json(status: int, json_data: Any) -> NoReturn:
    response.status = status
    response.content_type = "application/json"
    raise HTTPBytesResponse(status, body=orjson.dumps(json_data), headers=response.headers)  # type: ignore[arg-type]
