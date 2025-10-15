import torch



def main():
    print("Hello from first!")
    print(torch.__version__, torch.version.cuda, torch.cuda.is_available())



if __name__ == "__main__":
    main()
