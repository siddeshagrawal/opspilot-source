import os
import urllib.request


def main():
    for url in ('http://127.0.0.1:8000/ready','http://127.0.0.1:'+os.getenv('PORT','8501')+'/_stcore/health'):
        with urllib.request.urlopen(url,timeout=3) as response:
            if response.status!=200:raise SystemExit(1)


if __name__=='__main__':main()
