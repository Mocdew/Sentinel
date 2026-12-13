"""The web API (phase 6): a thin JSON layer over amlengine/dashboard/services.py.

Every route calls one service function. Roles, masking and the audit log stay in the
service layer; this package only adds sessions, HTTP and error codes.
"""
