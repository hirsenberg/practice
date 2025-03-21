#include <stdio.h>
int main()
{
	printf("请分别输入身高的英尺和英寸，");
	int foot, inch; // 将两个变量声明放在同一行
	scanf("%d %d", &foot, &inch);

	printf("身高是%f米。\n",
		((foot + inch / 12.0) * 0.3048));

	return 0;
}
