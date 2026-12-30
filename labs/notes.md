**python -m uvicorn src.api\_gateway.main:app --reload**
python -m uvicorn api\_gateway.main:app --reload

# sunt in directory C:\Users\damin\Documents\GitHub\DocuPulseMini\src
python -m uvicorn api_gateway.main:app --reload

# Nu merge, nu am ce sa ii fac.................

**http://localhost:8000/docs**

# nu merge 
# uv run fastapi dev main.py



GET /health



{

&#x20; "status": "healthy",

&#x20; "revision": "local"

}



POST /ingest



**pip freeze > requirements.txt #Retine, foarte important a scris all required files** 

**type requirements.txt # sa vezi ce este in directory**



C:\\Users\\damin\\Documents\\GitHub\\DocuPulseMini>docker ps

CONTAINER ID   IMAGE               COMMAND                  CREATED          STATUS          PORTS                                         NAMES

e4797be2f7c9   docupulse-gateway   "python -m uvicorn s…"   12 minutes ago   Up 12 minutes   0.0.0.0:8000->8000/tcp, \[::]:8000->8000/tcp   lucid\_khorana



DefaultEndpointsProtocol=http;

AccountName=devstoreaccount1;

AccountKey=Eby8vdM02xNoGV...

BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;



AZURITE\_CONNECTION\_STRING = (

&#x20;   "DefaultEndpointsProtocol=http;"

&#x20;   "AccountName=devstoreaccount1;"

&#x20;   "AccountKey="

&#x20;   "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=="

&#x20;   ";BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"

)



STORAGE\_CONNECTION\_STRING = (

&#x20;   "DefaultEndpointsProtocol=http;"

&#x20;   "AccountName=devstoreaccount1;"

&#x20;   "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"

&#x20;   "BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"

)

