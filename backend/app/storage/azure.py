"""Azure Blob Storage adapter (production). Credentials come from configuration / Key Vault."""
from azure.storage.blob import ContainerClient


class AzureBlobStorage:
    def __init__(self, connection_string: str, container: str):
        self.client = ContainerClient.from_connection_string(connection_string, container)
        try:
            self.client.create_container()
        except Exception:  # noqa: BLE001 - already exists
            pass

    def put(self, key: str, data: bytes) -> None:
        self.client.upload_blob(key, data, overwrite=True)

    def get(self, key: str) -> bytes:
        return self.client.download_blob(key).readall()

    def delete_prefix(self, prefix: str) -> int:
        n = 0
        for blob in self.client.list_blobs(name_starts_with=prefix.rstrip("/") + "/"):
            self.client.delete_blob(blob.name)
            n += 1
        return n
