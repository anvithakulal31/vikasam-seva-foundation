import mysql.connector

print("Starting database connection...")

try:
    db = mysql.connector.connect(
        host="localhost",
        user="root",
        password="YOUR_MYSQL_PASSWORD",
        database="vikasam_db"
    )

    if db.is_connected():
        print("Vikasam Database Connected Successfully!")

except mysql.connector.Error as e:
    print("Database Error:", e)