Azure Python Import Troubleshooting Guide
Symptom
VS Code shows errors such as:

from azure.storage.blob import BlobServiceClient
Error:

Import "azure.storage.blob" could not be resolved
Pylance(reportMissingImports)
Similar errors may appear for:

from azure.servicebus import ServiceBusClient
from azure.cosmos import CosmosClient
from openai import AzureOpenAI
Root Cause
In most cases, the packages are installed correctly but VS Code/Pylance is using a different Python interpreter than the one where the packages are installed.

This is especially common when using:

Virtual environments (.venv)
Conda environments
Multiple Python versions
Azure Functions projects
Dev Containers
WSL
Docker
Step 1 - Verify Package Installation
Check whether Python can see the package:

python -m pip show azure-storage-blob
python -m pip show azure-servicebus
python -m pip show azure-cosmos
python -m pip show openai
Expected result:

Name: azure-storage-blob
Version: 12.x.x
If not found:

python -m pip install azure-storage-blob
python -m pip install azure-servicebus
python -m pip install azure-cosmos
python -m pip install openai
Step 2 - Verify the Active Interpreter
Check which Python is being used:

python -c "import sys; print(sys.executable)"
Example:

C:\Projects\MyApp\.venv\Scripts\python.exe
Record this path.

Step 3 - Test the Import Directly
Run:

python -c "from azure.storage.blob import BlobServiceClient; print('OK')"
Expected output:

OK
If this succeeds:

Python can import the package.
The problem is VS Code/Pylance.
Step 4 - Select the Correct Interpreter in VS Code
Press:
Ctrl+Shift+P
Select:
Python: Select Interpreter
Choose the interpreter path returned by:
python -c "import sys; print(sys.executable)"
Reload VS Code:
Developer: Reload Window
Step 5 - Verify Pylance
After selecting the interpreter:

from azure.storage.blob import BlobServiceClient
The red underline should disappear.

Step 6 - Check Installed Azure Packages
Display all Azure SDK packages:

pip list | findstr azure
Windows

or

pip list | grep azure
Linux/macOS

Example:

azure-core         1.41.0
azure-cosmos       4.17.1
azure-functions    2.4.0
azure-servicebus   7.15.0
azure-storage-blob 12.31.1
If the package appears here, installation is usually not the issue.

Step 7 - Check for Name Conflicts
Verify your project does NOT contain files such as:

azure.py
openai.py
or folders:

azure/
openai/
These shadow the installed package and cause import failures.

Step 8 - Verify the Package Path
Check where Python loads the package from:

python -c "import azure.storage.blob; print(azure.storage.blob.__file__)"
Example:

C:\Projects\MyApp\.venv\Lib\site-packages\azure\storage\blob\__init__.py
If a valid path is shown, Python can locate the package.

Step 9 - Regenerate Virtual Environment
If problems persist:

Delete:

.venv
Create a new environment:

python -m venv .venv
Activate:

Windows:

.venv\Scripts\activate
Linux/macOS:

source .venv/bin/activate
Reinstall requirements:

pip install azure-storage-blob
pip install azure-servicebus
pip install azure-cosmos
pip install openai
or:

pip install -r requirements.txt
Quick Diagnostic Checklist
Can Python import the package?
python -c "from azure.storage.blob import BlobServiceClient; print('OK')"
✅ Yes → VS Code issue.

❌ No → Package installation issue.

Does pip show the package?
python -m pip show azure-storage-blob
✅ Yes → Installed.

❌ No → Install package.

Does Pylance still complain?
✅ Yes →

Check:

Python: Select Interpreter
and reload VS Code.

Recommended Project Setup
Create a virtual environment for every project:

python -m venv .venv
Install dependencies:

pip install -r requirements.txt
Always open VS Code from the project folder:

code .
Always select:

.venv
as the interpreter.

This prevents most Pylance import issues.