dc() {
    sudo docker-compose --env-file .env -f deployment/compose.yaml "$@"
}
