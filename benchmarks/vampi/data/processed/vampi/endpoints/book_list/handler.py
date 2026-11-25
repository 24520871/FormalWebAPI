import jsonschema
from api_views.users import token_validator, error_message_helper
from config import db
from api_views.json_schemas import *
from flask import jsonify, Response, request, json
from models.user_model import User
from models.books_model import Book
from app import vuln


def get_all_books():
    return_value = jsonify({'Books': Book.get_all_books()})
    return return_value
