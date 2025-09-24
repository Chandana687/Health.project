import psutil
import logging
import time
import json
import os
import argparse
from datetime import datetime
import smtplib
from email.mime.text import MimeText
import socket

# Configuration
CONFIG = {
    "CPU_THRESHOLD": 80.0,
    "MEMORY_THRESHOLD": 80.0,
    "DISK_THRESHOLD": 80.0,
    "PROCESS_THRESHOLD": 300,
    "CHECK_INTERVAL": 60,
    "TEMPERATURE_THRESHOLD": 80.0,
    "NETWORK_THRESHOLD_MB": 100,  # MB per second
    "LOG_FILE": "system_health.log",
    "ALERT_EMAIL": None,  # Set to enable email alerts
    "SMTP_SERVER": "smtp.gmail.com",
    "SMTP_PORT": 587
}

def load_config(config_file="config.json"):
    """Load configuration from JSON file"""
    if os.path.exists(config_file):
        try:
            with open(config_file, 'r') as f:
                user_config = json.load(f)
                CONFIG.update(user_config)
                logging.info(f"Configuration loaded from {config_file}")
        except Exception as e:
            logging.error(f"Error loading config: {e}")
    return CONFIG

def setup_logging():
    """Setup logging configuration"""
    logging.basicConfig(
        filename=CONFIG["LOG_FILE"],
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

def safe_check(check_func, check_name, default_return=None):
    """Safe execution wrapper for monitoring functions"""
    try:
        return check_func()
    except Exception as e:
        error_msg = f"{check_name} check failed: {str(e)}"
        logging.error(error_msg)
        return default_return

def check_cpu():
    """Check CPU usage"""
    cpu_usage = psutil.cpu_percent(interval=1)
    if cpu_usage > CONFIG["CPU_THRESHOLD"]:
        return f"High CPU usage: {cpu_usage}% (Threshold: {CONFIG['CPU_THRESHOLD']}%)"
    return None

def check_memory():
    """Check memory usage"""
    memory = psutil.virtual_memory()
    if memory.percent > CONFIG["MEMORY_THRESHOLD"]:
        return f"High Memory usage: {memory.percent}% (Threshold: {CONFIG['MEMORY_THRESHOLD']}%) - Available: {memory.available // (1024**3)}GB"
    return None

def check_disk():
    """Check disk usage"""
    disk = psutil.disk_usage('/')
    if disk.percent > CONFIG["DISK_THRESHOLD"]:
        return f"High Disk usage: {disk.percent}% (Threshold: {CONFIG['DISK_THRESHOLD']}%) - Free: {disk.free // (1024**3)}GB"
    return None

def check_processes():
    """Check number of running processes"""
    process_count = len(psutil.pids())
    if process_count > CONFIG["PROCESS_THRESHOLD"]:
        return f"Too many running processes: {process_count} (Threshold: {CONFIG['PROCESS_THRESHOLD']})"
    return None

def check_temperature():
    """Check system temperature (Linux only)"""
    if hasattr(psutil, "sensors_temperatures"):
        try:
            temps = psutil.sensors_temperatures()
            if temps:
                for name, entries in temps.items():
                    for entry in entries:
                        if entry.current > CONFIG["TEMPERATURE_THRESHOLD"]:
                            return f"High temperature: {entry.label or name} - {entry.current}°C (Threshold: {CONFIG['TEMPERATURE_THRESHOLD']}°C)"
        except Exception as e:
            return f"Temperature monitoring unavailable: {str(e)}"
    return None

def check_network():
    """Check network activity"""
    try:
        net_before = psutil.net_io_counters()
        time.sleep(1)  # Wait 1 second
        net_after = psutil.net_io_counters()
        
        bytes_sent = (net_after.bytes_sent - net_before.bytes_sent) / 1024 / 1024  # MB
        bytes_recv = (net_after.bytes_recv - net_before.bytes_recv) / 1024 / 1024  # MB
        
        if bytes_sent > CONFIG["NETWORK_THRESHOLD_MB"] or bytes_recv > CONFIG["NETWORK_THRESHOLD_MB"]:
            return f"High network activity: Sent: {bytes_sent:.2f}MB/s, Received: {bytes_recv:.2f}MB/s (Threshold: {CONFIG['NETWORK_THRESHOLD_MB']}MB/s)"
    except Exception as e:
        return f"Network monitoring failed: {str(e)}"
    return None

def get_system_info():
    """Get basic system information"""
    return {
        "hostname": socket.gethostname(),
        "cpu_cores": psutil.cpu_count(),
        "total_memory_gb": psutil.virtual_memory().total // (1024**3),
        "total_disk_gb": psutil.disk_usage('/').total // (1024**3),
        "boot_time": datetime.fromtimestamp(psutil.boot_time()).strftime("%Y-%m-%d %H:%M:%S")
    }

def send_email_alert(alerts, system_info):
    """Send email alert if configured"""
    if not CONFIG["ALERT_EMAIL"]:
        return
    
    try:
        subject = f"System Health Alert - {system_info['hostname']}"
        body = f"System Health Alerts detected:\n\n"
        body += "\n".join(f"• {alert}" for alert in alerts)
        body += f"\n\nSystem Info:\n"
        body += f"Hostname: {system_info['hostname']}\n"
        body += f"CPU Cores: {system_info['cpu_cores']}\n"
        body += f"Total Memory: {system_info['total_memory_gb']}GB\n"
        body += f"Total Disk: {system_info['total_disk_gb']}GB\n"
        body += f"Boot Time: {system_info['boot_time']}\n"
        body += f"Alert Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        # This is a basic email setup - you'd need to implement proper SMTP auth
        logging.info(f"Email alert would be sent to {CONFIG['ALERT_EMAIL']}")
        # Implement your email sending logic here
        
    except Exception as e:
        logging.error(f"Failed to send email alert: {e}")

def check_system_health():
    """Main system health check function"""
    alerts = []
    
    # Define checks to perform
    checks = [
        ("CPU", check_cpu),
        ("Memory", check_memory),
        ("Disk", check_disk),
        ("Processes", check_processes),
        ("Temperature", check_temperature),
        ("Network", check_network)
    ]
    
    # Execute all checks safely
    for check_name, check_func in checks:
        result = safe_check(check_func, check_name)
        if result:
            alerts.append(result)
    
    # Get system info for logging
    system_info = safe_check(get_system_info, "System Info", {})
    
    # Handle alerts
    if alerts:
        alert_message = f"ALERTS detected: {len(alerts)} issue(s)"
        print(f"🚨 {alert_message}")
        for alert in alerts:
            print(f"   • {alert}")
            logging.warning(alert)
        
        # Send email alerts if configured
        send_email_alert(alerts, system_info)
        
        return False, alerts
    else:
        healthy_message = "System is healthy"
        print(f"✅ {healthy_message}")
        logging.info(healthy_message)
        return True, []

def continuous_monitoring():
    """Run continuous monitoring"""
    print(f"Starting continuous system monitoring...")
    print(f"Check interval: {CONFIG['CHECK_INTERVAL']} seconds")
    print(f"Log file: {CONFIG['LOG_FILE']}")
    print("Press Ctrl+C to stop\n")
    
    try:
        while True:
            healthy, alerts = check_system_health()
            
            if not healthy:
                print(f"⚠️  {len(alerts)} alert(s) need attention")
            
            print(f"Next check in {CONFIG['CHECK_INTERVAL']} seconds...\n")
            time.sleep(CONFIG["CHECK_INTERVAL"])
            
    except KeyboardInterrupt:
        print("\nMonitoring stopped by user")
        logging.info("Monitoring stopped by user")

def main():
    """Main function"""
    parser = argparse.ArgumentParser(description='System Health Monitor')
    parser.add_argument('--continuous', '-c', action='store_true',
                       help='Run in continuous monitoring mode')
    parser.add_argument('--config', default='config.json',
                       help='Path to configuration file')
    parser.add_argument('--info', action='store_true',
                       help='Show system information and exit')
    
    args = parser.parse_args()
    
    # Load configuration
    load_config(args.config)
    setup_logging()
    
    # Log startup
    logging.info("System Health Monitor started")
    
    if args.info:
        # Show system information
        system_info = get_system_info()
        print("System Information:")
        for key, value in system_info.items():
            print(f"  {key.replace('_', ' ').title()}: {value}")
        return
    
    if args.continuous:
        continuous_monitoring()
    else:
        healthy, alerts = check_system_health()
        exit(0 if healthy else 1)

if __name__ == "__main__":
    main()