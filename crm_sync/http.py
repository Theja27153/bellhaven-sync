import time

import httpx

_ATTEMPTS = 3


def get_with_retry(client: httpx.Client, url: str, **kwargs) -> httpx.Response:
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            response = client.get(url, **kwargs)
            if response.status_code < 500:
                response.raise_for_status()
                return response
            failure: Exception = httpx.HTTPStatusError(
                f"{response.status_code} from {url}", request=response.request, response=response
            )
        except httpx.TransportError as error:
            failure = error
        if attempt < _ATTEMPTS:
            time.sleep(0.5 * 2**attempt)
    raise failure
