from django.contrib.auth import get_user_model

User = get_user_model()
u = User.objects.filter(username="azizbek").first()
print(u, getattr(u, "is_active", None))

# Agar user bo‘lsa, parolni va faollikni to‘g‘irlash:
if u:
  u.is_active = True
  u.set_password("test12345")
  u.save()
else:
  User.objects.create_user(username="azizbek", password="test12345")