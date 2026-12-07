const appDb = db.getSiblingDB('flask_db');
appDb.createUser({
  user: process.env.MONGODB_USERNAME,
  pwd: process.env.MONGODB_PASSWORD,
  roles: [{role: 'readWrite', db: 'flask_db'}]
});
