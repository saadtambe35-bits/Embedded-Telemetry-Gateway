CC = gcc
CFLAGS = -Wall -Wextra -Werror -std=c11 -O2
LDFLAGS = -lmosquitto
TARGET = build/sensor_node
SRCS = firmware/main.c firmware/ring_buffer.c firmware/sensor_sim.c firmware/mqtt_client.c

all: $(TARGET)

$(TARGET): $(SRCS) firmware/telemetry.h firmware/mqtt_client.h
	@mkdir -p build
	$(CC) $(CFLAGS) $(SRCS) -o $(TARGET) $(LDFLAGS)

clean:
	@rm -rf build
