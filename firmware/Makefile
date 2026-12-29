CXX ?= g++
CXXFLAGS ?= -std=c++17 -Wall -Wextra -Werror -O1 -g -fsanitize=address,undefined

test: build/test_protocol
	./build/test_protocol

build/test_protocol: test/test_protocol.cpp sensor_node/src/protocol.cpp sensor_node/src/protocol.h sensor_node/src/hal.h
	mkdir -p build
	$(CXX) $(CXXFLAGS) -o $@ test/test_protocol.cpp sensor_node/src/protocol.cpp

clean:
	rm -rf build

.PHONY: test clean
