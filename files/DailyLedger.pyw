"""Daily Ledger launcher - double click karo, CMD window nahi khulegi."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

from daily_ledger_v3 import App

App().mainloop()
