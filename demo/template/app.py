import requests


def fetch_widget(url: str) -> dict:
    response = requests.get(url)
    response.raise_for_status()
    return response.json()
