from django.shortcuts import render
from django.conf import settings
from pymongo import MongoClient
from .forms import DHCPRequestForm
from datetime import datetime
import re

# Conectar a MongoDB
client = MongoClient(settings.MONGODB_URI)
db = client[settings.MONGODB_DB]
leases_collection = db['leases']

# Diccionario para mantener leases activos en memoria
active_leases = {}

def validate_mac_address(mac):
    """Valida formato de dirección MAC"""
    pattern = r'^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$'
    return re.match(pattern, mac) is not None

def mac_to_eui64(mac, prefix='2001:db8::'):
    """Convierte MAC address a IPv6 usando EUI-64"""
    # Remover separadores y convertir a lista de bytes
    mac_bytes = mac.replace(':', '').lower()
    
    # Convertir cada par de caracteres hex a int
    bytes_list = [int(mac_bytes[i:i+2], 16) for i in range(0, 12, 2)]
    
    # Operación bitwise: Toggle 7th bit (universal/local bit)
    bytes_list[0] ^= 0x02  # XOR con 00000010
    
    # Insertar FFFE en el medio
    eui64 = bytes_list[:3] + [0xff, 0xfe] + bytes_list[3:]
    
    # Formatear como IPv6
    ipv6_suffix = ':'.join([f'{eui64[i]:02x}{eui64[i+1]:02x}' 
                            for i in range(0, 8, 2)])
    
    return f'{prefix}{ipv6_suffix}'

def check_mac_parity(mac):
    """Operación bitwise: verifica si la suma de bytes es par o impar"""
    mac_bytes = mac.replace(':', '')
    total = sum(int(mac_bytes[i:i+2], 16) for i in range(0, 12, 2))
    
    # Usar bitwise AND para verificar si es par o impar
    is_even = (total & 1) == 0
    
    return 'even' if is_even else 'odd'

def assign_ipv4(mac):
    """Asigna IPv4 desde el rango 192.168.1.0/24"""
    # Si ya existe lease activo, retornar la misma IP
    if mac in active_leases and active_leases[mac]['dhcp_version'] == 'DHCPv4':
        return active_leases[mac]['assigned_ip']
    
    # Generar nueva IP basada en los últimos bytes del MAC
    mac_bytes = mac.replace(':', '')
    last_byte = int(mac_bytes[-2:], 16)
    
    # Asegurar que está en el rango válido (10-254)
    ip_last_octet = (last_byte % 245) + 10
    assigned_ip = f'192.168.1.{ip_last_octet}'
    
    return assigned_ip

def index(request):
    """Vista principal para asignar direcciones IP"""
    result = None
    error = None
    
    if request.method == 'POST':
        form = DHCPRequestForm(request.POST)
        if form.is_valid():
            mac_address = form.cleaned_data['mac_address'].upper()
            dhcp_version = form.cleaned_data['dhcp_version']
            
            # Validar MAC address
            if not validate_mac_address(mac_address):
                error = 'Invalid MAC address format. Use format: 00:1A:2B:3C:4D:5E'
            else:
                # Verificar paridad usando bitwise
                parity = check_mac_parity(mac_address)
                
                # Asignar IP según versión DHCP
                if dhcp_version == 'DHCPv6':
                    assigned_ip = mac_to_eui64(mac_address)
                else:  # DHCPv4
                    assigned_ip = assign_ipv4(mac_address)
                
                # Lease time
                lease_time = '3600 seconds'
                timestamp = datetime.utcnow().isoformat() + 'Z'
                
                # Guardar en diccionario de leases activos
                active_leases[mac_address] = {
                    'assigned_ip': assigned_ip,
                    'dhcp_version': dhcp_version,
                    'lease_time': lease_time,
                    'timestamp': timestamp
                }
                
                # Guardar en MongoDB
                lease_document = {
                    'mac_address': mac_address,
                    'dhcp_version': dhcp_version,
                    'assigned_ip': assigned_ip,
                    'lease_time': lease_time,
                    'timestamp': timestamp,
                    'mac_parity': parity
                }
                
                leases_collection.insert_one(lease_document)
                
                result = {
                    'mac_address': mac_address,
                    'dhcp_version': dhcp_version,
                    'assigned_ip': assigned_ip,
                    'lease_time': lease_time,
                    'timestamp': timestamp,
                    'mac_parity': parity
                }
    else:
        form = DHCPRequestForm()
    
    context = {
        'form': form,
        'result': result,
        'error': error
    }
    
    return render(request, 'network/index.html', context)

def view_leases(request):
    """Vista para mostrar todos los leases guardados"""
    # Obtener todos los leases de MongoDB
    leases = list(leases_collection.find().sort('timestamp', -1))
    
    context = {
        'leases': leases
    }
    
    return render(request, 'network/leases.html', context)
