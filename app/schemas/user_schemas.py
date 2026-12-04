from datetime import datetime
import re
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator, ConfigDict, model_validator


# ========================================
# 📝 ESQUEMAS BASE DE USUARIO
# ========================================

class UserBase(BaseModel):
    """Esquema base de usuario"""
    email: EmailStr = Field(..., description="Email address of the user")
    name: str = Field(..., min_length=2, max_length=100, description="Full name of the user")

class UserCreate(UserBase):
    """Esquema para creación de usuario"""
    password: str = Field(
        ..., 
        min_length=8, 
        max_length=128,
        description="Password (min 8 chars, must include uppercase, lowercase, digit, special char)"
    )
    password_confirm: str = Field(
        ..., 
        description="Password confirmation (must match password)"
    )
    
    @field_validator('email')
    def email_must_be_lowercase(cls, v):
        return v.lower().strip()
    
    @field_validator('name')
    def name_must_be_clean(cls, v):
        v = v.strip()
        if len(v) < 2:
            raise ValueError("El nombre es demasiado corto")
        return v
    
    @field_validator('password_confirm')
    def passwords_match(cls, v, info):
        if 'password' in info.data and v != info.data['password']:
            raise ValueError('Las contraseñas no coinciden')
        return v

    @field_validator("password")
    def password_must_be_strong(cls, v):
        if (
            not re.search(r"[A-Z]", v) or       # Mayúscula
            not re.search(r"[a-z]", v) or       # Minúscula
            not re.search(r"\d", v) or          # Dígito
            not re.search(r"[^\w\s]", v)        # Carácter especial
        ):
            raise ValueError("La contraseña debe incluir al menos una mayúscula, una minúscula, un número y un carácter especial")
        return v


class UserUpdate(BaseModel):
    """Esquema para actualización de usuario"""
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    email: Optional[EmailStr] = None

    @model_validator(mode="before")
    @classmethod
    def at_least_one_field(cls, data):
        if not data.get('name') and not data.get('email'):
            raise ValueError("Debes proporcionar al menos 'name' o 'email'")
        return data


class UserInfoResponse(BaseModel):
    """Esquema de respuesta con información del usuario"""
    id: int
    email: str
    name: str
    role: str  
    created_at: datetime
    last_login: Optional[datetime] = None
    is_active: bool = True
    two_factor_enabled: bool
    profile_photo_url: Optional[str] = None
    # False en cuentas creadas con Google: confirman acciones con su correo
    has_password: bool = True
    
    model_config = ConfigDict(from_attributes=True)

class UserManagementResponse(BaseModel):
    """Respuesta para operaciones de gestión de usuarios"""
    message: str
    user_id: int
    user_email: str
    new_role: str  
    updated_by: str
    updated_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


# ========================================
# ESQUEMAS DE ADMINISTRACIÓN
# ========================================

class UserListFilters(BaseModel):
    """Filtros para listado de usuarios"""
    active_only: bool = Field(True, description="Only return active users")
    role: Optional[str] = Field(
        None, 
        description="Filter by role",
        pattern="^(admin|user)$"
    )
    search: Optional[str] = Field(
        None, 
        min_length=2,
        description="Search in name or email"
    )
    created_after: Optional[datetime] = Field(None, description="Filter users created after date")
    created_before: Optional[datetime] = Field(None, description="Filter users created before date")
    
    model_config = ConfigDict(from_attributes=True)


# ========================================
# ESQUEMAS PARA NOTIFICACIONES
# ========================================


class SecurityAlert(BaseModel):
    """Alerta de seguridad"""
    alert_id: str
    user_id: int
    alert_type: str = Field(..., pattern="^(login|suspicious_activity|password_change|account_locked)$")
    severity: str = Field(..., pattern="^(low|medium|high|critical)$")
    message: str
    details: dict
    created_at: datetime
    acknowledged: bool = False
    acknowledged_at: Optional[datetime] = None
