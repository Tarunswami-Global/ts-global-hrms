"""Configuration bridge reading Supabase settings from TS Global HRMS secrets / env."""

from automation.utils.supabase_client import get_supabase_config

SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, _ = get_supabase_config()
SUPABASE_URL = SUPABASE_URL.rstrip("/")
