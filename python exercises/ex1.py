
def prime(n):
    if n <= 1:
        return False
    if n!=2 and n%2==0:
        return False
    for i in range(2, n):
        if n % i == 0:
            return False
    return True
n=float(input("enter a number"))
if prime(n):
    print("it is a prime number")
else:
    print("it is not a prime number")


