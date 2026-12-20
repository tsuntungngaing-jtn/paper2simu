"""Host-enrolled local stdio transport. No command or path arguments."""
import os
from pathlib import Path
import sys

if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from server.managed_workflow import Service,create
    service=Service(os.environ["P2S_ENROLLMENT"],os.environ["P2S_ENROLLMENT_SHA256"])
    try:
        create(service).run(transport="stdio")
    finally:
        service.close()
