from flask import Flask, request, jsonify
from pymongo import MongoClient
from bson.objectid import ObjectId # Import for handling MongoDB's _id
from flask_bcrypt import Bcrypt
from flask_jwt_extended import JWTManager, create_access_token, jwt_required, get_jwt_identity
from datetime import datetime
import os
from flask_cors import CORS
from dotenv import load_dotenv # Import for environment variables

# Load environment variables from .env file
load_dotenv()

app = Flask(__name__)
CORS(app) 

# Configuration from .env
app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", "your_fallback_secret") 
bcrypt = Bcrypt(app)
jwt = JWTManager(app)

# ---- MongoDB connection ----
# Get URI from .env file
MONGO_URI = os.getenv("MONGO_URI")

if not MONGO_URI:
    # Handle the case where the URI is missing
    print("FATAL ERROR: MONGO_URI is not set in the .env file.")
    exit(1)

client = MongoClient(MONGO_URI)
db = client["surgical"]

# ---- Collections ----
users = db["users"]
products = db["products"]
orders = db["orders"]

# Helper function to convert ObjectId to string in a dictionary
def serialize_doc(doc):
    if doc and "_id" in doc:
        doc["_id"] = str(doc["_id"])
    return doc
# ---------- ROOT ROUTE (Fixes the 404 on the base URL) ----------
@app.route("/", methods=["GET"])
def home():
    return jsonify({"message": "Welcome to the Surgical Shop API! Use /signup, /login, or /products endpoints."})

# ---------- AUTH ROUTES ----------
@app.route("/signup", methods=["POST"])
def signup():
    data = request.get_json()
    if users.find_one({"email": data["email"]}):
        return jsonify({"error": "User already exists"}), 400
    hashed_pw = bcrypt.generate_password_hash(data["password"]).decode("utf-8")
    users.insert_one({
        "name": data["name"],
        "email": data["email"],
        "password": hashed_pw,
        "role": data.get("role", "buyer")
    })
    return jsonify({"message": "Signup successful"}), 201


@app.route("/login", methods=["POST"])
def login():
    data = request.get_json()
    user = users.find_one({"email": data["email"]})
    if not user or not bcrypt.check_password_hash(user["password"], data["password"]):
        return jsonify({"error": "Invalid credentials"}), 401
    
    # Use user's MongoDB ID as identity for the token
    token = create_access_token(identity=str(user["_id"])) 
    return jsonify({"token": token, "user_id": str(user["_id"])})


# ---------- INVENTORY ----------
@app.route("/products", methods=["GET"])
def get_products():
    # Convert ObjectId to string for all documents
    items = [serialize_doc(item) for item in products.find()]
    return jsonify(items)

@app.route("/add_product", methods=["POST"])
@jwt_required()
def add_product():
    # Optional: You might want to check if the current user is an admin/seller before allowing this
    data = request.get_json()
    products.insert_one({
        "product_id": data["product_id"],
        "name": data["name"],
        "category": data["category"],
        "price": data["price"],
        "stock": data["stock"],
        "reorder_level": data["reorder_level"]
    })
    return jsonify({"message": "Product added"}), 201


# ---------- SEARCH & FILTER ----------
@app.route("/search", methods=["GET"])
def search_product():
    keyword = request.args.get("keyword", "")
    
    # Find results and convert ObjectId to string
    results = [serialize_doc(item) for item in products.find(
        {"name": {"$regex": keyword, "$options": "i"}}
    )]
    return jsonify(results)


# ---------- ORDER PROCESS ----------
@app.route("/order", methods=["POST"])
@jwt_required()
def place_order():
    current_user_id = get_jwt_identity()
    data = request.get_json()
    items = data["items"]
    
    # Transaction-like logic
    for item in items:
        prod = products.find_one({"product_id": item["product_id"]})
        if not prod or prod["stock"] < item["quantity"]:
            return jsonify({"error": f"Product ID {item['product_id']} out of stock or does not exist"}), 400
        
        # Atomically decrease stock
        products.update_one(
            {"product_id": item["product_id"]},
            {"$inc": {"stock": -item["quantity"]}}
        )
        
    orders.insert_one({
        "user_id": current_user_id,
        "items": items,
        "status": "Pending",
        "timestamp": datetime.utcnow()
    })
    return jsonify({"message": "Order placed successfully"})


if __name__ == "__main__":
    app.run(debug=True,port=5001)