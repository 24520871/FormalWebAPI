import re
import jsonschema
import jwt
from config import db, vuln_app
from api_views.json_schemas import *
from flask import jsonify, Response, request, json
from models.user_model import User
from app import vuln


def get_all_users():
    return_value = jsonify({'users': User.get_all_users()})
    return return_value
