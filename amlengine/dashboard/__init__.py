"""Phase 5: the dashboard. One screen per role, over a small database built from the run folders.

  db.py          the database: tables, loading run folders, the action log
  connectors.py  where customer evidence comes from (file exports now; bank systems later)
  services.py    everything a screen can do, with the role checks; screens call only this
  access.py      sign-in, roles and hiding personal data
  app.py         the Streamlit screens
"""
