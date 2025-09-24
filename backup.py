#!/usr/bin/env python3
"""
Automated Backup Solution
Supports local, remote (SSH/SFTP), and cloud storage backups
"""

import os
import sys
import json
import logging
import argparse
import tarfile
import zipfile
import hashlib
import datetime
from pathlib import Path
import shutil
import smtplib
from email.mime.text import MimeText
from email.mime.multipart import MimeMultipart

# Third-party imports (install with pip)
try:
    import paramiko  # For SSH/SFTP backups
except ImportError:
    paramiko = None

try:
    from google.cloud import storage  # Google Cloud Storage
except ImportError:
    storage = None

try:
    import boto3  # AWS S3
except ImportError:
    boto3 = None

# Configuration
DEFAULT_CONFIG = {
    "backup_source": "/path/to/backup",
    "backup_destinations": {
        "local": "/backups",
        "remote": {
            "host": "example.com",
            "username": "user",
            "password": "pass",  # Use key-based auth instead
            "path": "/backups"
        },
        "s3": {
            "bucket": "my-backup-bucket",
            "region": "us-east-1"
        },
        "gcs": {
            "bucket": "my-backup-bucket"
        }
    },
    "compression": "gz",  # gz, bz2, zip, or none
    "keep_backups": 7,  # Number of backups to keep
    "log_file": "backup.log",
    "email_alerts": {
        "enabled": False,
        "smtp_server": "smtp.gmail.com",
        "smtp_port": 587,
        "sender": "backup@example.com",
        "recipient": "admin@example.com"
    }
}

class BackupManager:
    def __init__(self, config_file="backup_config.json"):
        self.config = self.load_config(config_file)
        self.setup_logging()
        self.backup_report = {
            "timestamp": datetime.datetime.now().isoformat(),
            "success": True,
            "errors": [],
            "files_backed_up": 0,
            "total_size": 0,
            "backup_file": "",
            "destinations": {}
        }
    
    def load_config(self, config_file):
        """Load configuration from JSON file"""
        if os.path.exists(config_file):
            with open(config_file, 'r') as f:
                user_config = json.load(f)
                # Deep merge with defaults
                config = self.deep_merge(DEFAULT_CONFIG, user_config)
        else:
            # Create default config file
            with open(config_file, 'w') as f:
                json.dump(DEFAULT_CONFIG, f, indent=2)
            print(f"Created default config file: {config_file}")
            config = DEFAULT_CONFIG
        
        return config
    
    def deep_merge(self, base, update):
        """Deep merge two dictionaries"""
        result = base.copy()
        for key, value in update.items():
            if isinstance(value, dict) and key in result and isinstance(result[key], dict):
                result[key] = self.deep_merge(result[key], value)
            else:
                result[key] = value
        return result
    
    def setup_logging(self):
        """Setup logging configuration"""
        logging.basicConfig(
            filename=self.config["log_file"],
            level=logging.INFO,
            format="%(asctime)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        logging.info("Backup process started")
    
    def validate_source(self):
        """Validate backup source directory"""
        source = self.config["backup_source"]
        if not os.path.exists(source):
            raise FileNotFoundError(f"Backup source does not exist: {source}")
        if not os.path.isdir(source):
            raise NotADirectoryError(f"Backup source is not a directory: {source}")
        return True
    
    def create_backup_archive(self):
        """Create compressed backup archive"""
        source = self.config["backup_source"]
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_name = f"backup_{timestamp}"
        
        if self.config["compression"] == "zip":
            backup_file = f"{backup_name}.zip"
            return self.create_zip_archive(source, backup_file)
        else:
            # Use tar with compression
            ext = self.config["compression"] if self.config["compression"] != "none" else ""
            backup_file = f"{backup_name}.tar{'.' + ext if ext else ''}"
            return self.create_tar_archive(source, backup_file, backup_name)
    
    def create_tar_archive(self, source, backup_file, backup_name):
        """Create tar archive with optional compression"""
        compression_map = {
            "gz": "gz",
            "bz2": "bz2",
            "none": ""
        }
        
        compression = compression_map.get(self.config["compression"], "gz")
        mode = f"w:{compression}" if compression else "w"
        
        with tarfile.open(backup_file, mode) as tar:
            tar.add(source, arcname=backup_name)
        
        file_size = os.path.getsize(backup_file)
        self.backup_report["files_backed_up"] = self.count_files(source)
        self.backup_report["total_size"] = file_size
        self.backup_report["backup_file"] = backup_file
        
        logging.info(f"Created backup archive: {backup_file} ({file_size} bytes)")
        return backup_file
    
    def create_zip_archive(self, source, backup_file):
        """Create zip archive"""
        with zipfile.ZipFile(backup_file, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for root, dirs, files in os.walk(source):
                for file in files:
                    file_path = os.path.join(root, file)
                    arcname = os.path.relpath(file_path, start=source)
                    zipf.write(file_path, arcname)
        
        file_size = os.path.getsize(backup_file)
        self.backup_report["files_backed_up"] = self.count_files(source)
        self.backup_report["total_size"] = file_size
        self.backup_report["backup_file"] = backup_file
        
        logging.info(f"Created zip backup: {backup_file} ({file_size} bytes)")
        return backup_file
    
    def count_files(self, directory):
        """Count files in directory recursively"""
        count = 0
        for root, dirs, files in os.walk(directory):
            count += len(files)
        return count
    
    def backup_to_local(self, backup_file):
        """Backup to local destination"""
        local_dest = self.config["backup_destinations"]["local"]
        os.makedirs(local_dest, exist_ok=True)
        
        dest_path = os.path.join(local_dest, os.path.basename(backup_file))
        shutil.copy2(backup_file, dest_path)
        
        # Clean up old backups
        self.cleanup_old_backups(local_dest)
        
        self.backup_report["destinations"]["local"] = {
            "success": True,
            "path": dest_path
        }
        logging.info(f"Backed up to local: {dest_path}")
    
    def backup_to_remote(self, backup_file):
        """Backup to remote server via SFTP"""
        if paramiko is None:
            raise ImportError("paramiko not installed. Install with: pip install paramiko")
        
        remote_config = self.config["backup_destinations"]["remote"]
        try:
            transport = paramiko.Transport((remote_config["host"], 22))
            transport.connect(username=remote_config["username"], 
                            password=remote_config.get("password"))
            sftp = paramiko.SFTPClient.from_transport(transport)
            
            remote_path = os.path.join(remote_config["path"], os.path.basename(backup_file))
            sftp.put(backup_file, remote_path)
            
            sftp.close()
            transport.close()
            
            self.backup_report["destinations"]["remote"] = {
                "success": True,
                "host": remote_config["host"],
                "path": remote_path
            }
            logging.info(f"Backed up to remote: {remote_config['host']}:{remote_path}")
            
        except Exception as e:
            self.backup_report["success"] = False
            self.backup_report["errors"].append(f"Remote backup failed: {str(e)}")
            logging.error(f"Remote backup failed: {e}")
    
    def backup_to_s3(self, backup_file):
        """Backup to AWS S3"""
        if boto3 is None:
            raise ImportError("boto3 not installed. Install with: pip install boto3")
        
        s3_config = self.config["backup_destinations"]["s3"]
        try:
            s3 = boto3.client('s3', region_name=s3_config["region"])
            bucket_name = s3_config["bucket"]
            s3_key = os.path.basename(backup_file)
            
            s3.upload_file(backup_file, bucket_name, s3_key)
            
            self.backup_report["destinations"]["s3"] = {
                "success": True,
                "bucket": bucket_name,
                "key": s3_key
            }
            logging.info(f"Backed up to S3: {bucket_name}/{s3_key}")
            
        except Exception as e:
            self.backup_report["success"] = False
            self.backup_report["errors"].append(f"S3 backup failed: {str(e)}")
            logging.error(f"S3 backup failed: {e}")
    
    def backup_to_gcs(self, backup_file):
        """Backup to Google Cloud Storage"""
        if storage is None:
            raise ImportError("google-cloud-storage not installed. Install with: pip install google-cloud-storage")
        
        gcs_config = self.config["backup_destinations"]["gcs"]
        try:
            client = storage.Client()
            bucket = client.bucket(gcs_config["bucket"])
            blob = bucket.blob(os.path.basename(backup_file))
            
            blob.upload_from_filename(backup_file)
            
            self.backup_report["destinations"]["gcs"] = {
                "success": True,
                "bucket": gcs_config["bucket"],
                "blob": blob.name
            }
            logging.info(f"Backed up to GCS: {gcs_config['bucket']}/{blob.name}")
            
        except Exception as e:
            self.backup_report["success"] = False
            self.backup_report["errors"].append(f"GCS backup failed: {str(e)}")
            logging.error(f"GCS backup failed: {e}")
    
    def cleanup_old_backups(self, backup_dir):
        """Remove old backups beyond retention policy"""
        keep_count = self.config["keep_backups"]
        
        try:
            backup_files = []
            for file in os.listdir(backup_dir):
                if file.startswith("backup_") and (file.endswith(".tar") or 
                                                 file.endswith(".tar.gz") or 
                                                 file.endswith(".tar.bz2") or 
                                                 file.endswith(".zip")):
                    file_path = os.path.join(backup_dir, file)
                    backup_files.append((file_path, os.path.getctime(file_path)))
            
            # Sort by creation time (oldest first)
            backup_files.sort(key=lambda x: x[1])
            
            # Remove oldest backups beyond retention limit
            if len(backup_files) > keep_count:
                for i in range(len(backup_files) - keep_count):
                    os.remove(backup_files[i][0])
                    logging.info(f"Removed old backup: {backup_files[i][0]}")
                    
        except Exception as e:
            logging.warning(f"Cleanup failed: {e}")
    
    def send_email_report(self):
        """Send email report on backup status"""
        if not self.config["email_alerts"]["enabled"]:
            return
        
        email_config = self.config["email_alerts"]
        
        try:
            subject = "Backup SUCCESS" if self.backup_report["success"] else "Backup FAILED"
            body = self.generate_report_text()
            
            msg = MimeMultipart()
            msg['From'] = email_config["sender"]
            msg['To'] = email_config["recipient"]
            msg['Subject'] = subject
            
            msg.attach(MimeText(body, 'plain'))
            
            server = smtplib.SMTP(email_config["smtp_server"], email_config["smtp_port"])
            server.starttls()
            # Note: You'd need to add authentication here
            server.send_message(msg)
            server.quit()
            
            logging.info("Email report sent")
            
        except Exception as e:
            logging.error(f"Failed to send email: {e}")
    
    def generate_report_text(self):
        """Generate human-readable backup report"""
        report = []
        report.append("=== BACKUP REPORT ===")
        report.append(f"Timestamp: {self.backup_report['timestamp']}")
        report.append(f"Status: {'SUCCESS' if self.backup_report['success'] else 'FAILED'}")
        report.append(f"Files backed up: {self.backup_report['files_backed_up']}")
        report.append(f"Total size: {self.backup_report['total_size']} bytes")
        report.append(f"Backup file: {self.backup_report['backup_file']}")
        
        report.append("\nDestinations:")
        for dest, info in self.backup_report['destinations'].items():
            report.append(f"  {dest}: {'SUCCESS' if info['success'] else 'FAILED'}")
        
        if self.backup_report['errors']:
            report.append("\nErrors:")
            for error in self.backup_report['errors']:
                report.append(f"  - {error}")
        
        return "\n".join(report)
    
    def run_backup(self):
        """Execute the complete backup process"""
        try:
            # Validate source
            self.validate_source()
            
            # Create backup archive
            backup_file = self.create_backup_archive()
            
            # Backup to configured destinations
            destinations = self.config["backup_destinations"]
            
            if "local" in destinations:
                self.backup_to_local(backup_file)
            
            if "remote" in destinations and destinations["remote"].get("host"):
                self.backup_to_remote(backup_file)
            
            if "s3" in destinations and destinations["s3"].get("bucket"):
                self.backup_to_s3(backup_file)
            
            if "gcs" in destinations and destinations["gcs"].get("bucket"):
                self.backup_to_gcs(backup_file)
            
            # Cleanup temporary backup file
            if os.path.exists(backup_file):
                os.remove(backup_file)
            
            # Send report
            self.send_email_report()
            
            # Print report
            print(self.generate_report_text())
            
            logging.info("Backup process completed")
            return self.backup_report["success"]
            
        except Exception as e:
            self.backup_report["success"] = False
            self.backup_report["errors"].append(f"Backup process failed: {str(e)}")
            logging.error(f"Backup process failed: {e}")
            print(f"Backup failed: {e}")
            return False

def main():
    parser = argparse.ArgumentParser(description="Automated Backup Solution")
    parser.add_argument("--config", "-c", default="backup_config.json",
                       help="Path to configuration file")
    parser.add_argument("--source", "-s", help="Override backup source directory")
    parser.add_argument("--dest", "-d", help="Override local destination directory")
    parser.add_argument("--list-config", action="store_true",
                       help="Show current configuration")
    
    args = parser.parse_args()
    
    # Create backup manager
    backup_mgr = BackupManager(args.config)
    
    # Override config if provided
    if args.source:
        backup_mgr.config["backup_source"] = args.source
    if args.dest:
        backup_mgr.config["backup_destinations"]["local"] = args.dest
    
    if args.list_config:
        print("Current Configuration:")
        print(json.dumps(backup_mgr.config, indent=2))
        return
    
    # Run backup
    success = backup_mgr.run_backup()
    sys.exit(0 if success else 1)

if __name__ == "__main__":
    main()