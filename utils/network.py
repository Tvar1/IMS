import requests

def is_online():
    try:
        requests.get("https://supabase.io", timeout=2)
        return True
    except:
        return False
