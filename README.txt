to do:
1. open termux
2. type clear (optional but recommended)
3. type "touch GeminiAgent.py"
4. then "nano GeminiAgent.py" copy paste what i provided in GeminiAgent.py
5. click CTRL+O, the CTRL+X
6. type "touch api.txt"
7. type your API Key inside it then CTRL+O, CTRL+X

Alternative Approach:
you can download GeminiAgent.py
then type
"cd /storage/downloads"
then
"cp GeminiAgent.py /data/data/com.termux/files/home"
now all you need is the api.txt which you can follow the instructions above again

REQUIREMENTS:
type these in ~/bashrc

nano ~/.baahrc
alias gemini='python ~/GeminiAgent.py'
export GEMINI_API_KEY="your_api_key_here"
export GEMINI_API_KEY="your_api_key_here"
and then source ~/.bashrc