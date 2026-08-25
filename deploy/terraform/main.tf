# =============================================================================
# Terraform: поднимает VPS + firewall + DNS-запись для сайта.
# Провайдер Hetzner Cloud как самый дешёвый вход; для Timeweb/Beget — аналогично
# их провайдерам. Состояние храните в S3-совместимом backend (см. комментарий).
#
# terraform init && terraform plan -var="hcloud_token=..." && terraform apply
# =============================================================================

terraform {
  required_version = ">= 1.6"
  # backend "s3" {                                  # пример: state вне ноутбука
  #   bucket = "twitch-agg-tfstate"
  #   key    = "prod/terraform.tfstate"
  #   region = "us-east-1"
  #   endpoints = { s3 = "https://storage.yandexcloud.net" }
  # }
  required_providers {
    hcloud = { source = "hetznercloud/hcloud", version = "~> 1.45" }
  }
}

variable "hcloud_token" { type = string, sensitive = true }
variable "server_type"  { type = string, default = "cx22" }   # 2 vCPU / 4GB
variable "domain"       { type = string, default = "bots.example.com" }
variable "ssh_pubkey"   { type = string }

resource "hcloud_ssh_key" "deploy" {
  name       = "twitch-agg-deploy"
  public_key = var.ssh_pubkey
}

resource "hcloud_firewall" "web" {
  name = "twitch-agg-web"
  rule {
    direction  = "in"
    protocol   = "tcp"
    port       = "22"
    source_ips = ["0.0.0.0/0"]          # TODO: сузьте до вашего офисного IP
  }
  rule { direction = "in", protocol = "tcp", port = "80",  source_ips = ["0.0.0.0/0"] }
  rule { direction = "in", protocol = "tcp", port = "443", source_ips = ["0.0.0.0/0"] }
}

resource "hcloud_server" "vps" {
  name        = "twitch-agg-prod"
  image       = "ubuntu-24.04"
  server_type = var.server_type
  location    = "hel1"
  ssh_keys    = [hcloud_ssh_key.deploy.id]
  firewall_ids = [hcloud_firewall.web.id]

  user_data = <<-CLOUD_INIT
    #!/bin/bash
    apt-get update && apt-get install -y docker.io docker-compose-v2
    systemctl enable --now docker
  CLOUD_INIT

  labels = { project = "twitch-agg", env = "prod" }
}

resource "hcloud_volume" "data" {
  name       = "twitch-agg-data"
  size       = 10
  server_id  = hcloud_server.vps.id
  automount  = false
  format     = "ext4"
}

output "server_ip"   { value = hcloud_server.vps.ipv4_address }
# DNS A-запись ${var.domain} -> server_ip создаётся у регистратора домена.
